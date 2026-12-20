#!/usr/bin/env python3
"""
Obsidian Vault Backup & Integrity Engine
Validates Obsidian canvas node graphs, markdown links, generates backup archives,
and calculates cryptographic file manifests.
"""

import os
import sys
import json
import hashlib
import zipfile
import re
from pathlib import Path
from typing import Dict, List, Tuple, Any

IGNORED_PATTERNS = [
    ".git",
    ".obsidian/workspace.json",
    ".obsidian/workspace-mobile.json",
    ".obsidian/cache",
    ".trash",
    "__pycache__",
    ".pytest_cache",
    "backups"
]


class VaultValidator:
    def __init__(self, vault_root: str):
        self.root = Path(vault_root).resolve()

    def is_ignored(self, path: Path) -> bool:
        rel_path = path.relative_to(self.root).as_posix()
        for pattern in IGNORED_PATTERNS:
            if pattern in rel_path or rel_path.startswith(pattern):
                return True
        return False

    def validate_canvas_file(self, canvas_path: Path) -> Tuple[bool, List[str], Dict[str, int]]:
        errors = []
        stats = {"nodes": 0, "edges": 0}

        try:
            with open(canvas_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            return False, [f"Invalid JSON in canvas {canvas_path.name}: {str(e)}"], stats

        if not isinstance(data, dict):
            return False, [f"Canvas root must be a JSON object: {canvas_path.name}"], stats

        nodes = data.get("nodes", [])
        edges = data.get("edges", [])

        if not isinstance(nodes, list) or not isinstance(edges, list):
            return False, [f"Nodes and edges must be lists in: {canvas_path.name}"], stats

        node_ids = set()
        for idx, node in enumerate(nodes):
            if not isinstance(node, dict):
                errors.append(f"Node at index {idx} is not an object")
                continue
            nid = node.get("id")
            if not nid:
                errors.append(f"Node at index {idx} lacks an id")
            elif nid in node_ids:
                errors.append(f"Duplicate node id '{nid}'")
            else:
                node_ids.add(nid)

            # Geometry validation
            for geom in ("x", "y", "width", "height"):
                if geom in node and not isinstance(node[geom], (int, float)):
                    errors.append(f"Node '{nid}' has non-numeric {geom}: {node[geom]}")

        # Edge validation
        for idx, edge in enumerate(edges):
            if not isinstance(edge, dict):
                errors.append(f"Edge at index {idx} is not an object")
                continue
            eid = edge.get("id")
            from_node = edge.get("fromNode")
            to_node = edge.get("toNode")

            if not from_node or from_node not in node_ids:
                errors.append(f"Edge '{eid}' references unknown fromNode: '{from_node}'")
            if not to_node or to_node not in node_ids:
                errors.append(f"Edge '{eid}' references unknown toNode: '{to_node}'")

        stats["nodes"] = len(node_ids)
        stats["edges"] = len(edges)
        return len(errors) == 0, errors, stats

    def validate_markdown_file(self, md_path: Path) -> Tuple[bool, List[str], List[str]]:
        errors = []
        wikilinks = []

        try:
            with open(md_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            return False, [f"File is not valid UTF-8: {md_path.name}"], []
        except Exception as e:
            return False, [f"Error reading {md_path.name}: {str(e)}"], []

        # Find wikilinks [[Target]] or [[Target|Alias]]
        links = re.findall(r"\[\[(.*?)\]\]", content)
        for link in links:
            target = link.split("|")[0].split("#")[0].strip()
            if target:
                wikilinks.append(target)

        return len(errors) == 0, errors, wikilinks

    def run_full_validation(self) -> Dict[str, Any]:
        results = {
            "valid": True,
            "canvases": {},
            "markdown_files": {},
            "errors": [],
            "total_nodes": 0,
            "total_edges": 0,
            "total_files_scanned": 0
        }

        for path in self.root.rglob("*"):
            if path.is_dir() or self.is_ignored(path):
                continue

            results["total_files_scanned"] += 1

            if path.suffix == ".canvas":
                valid, errors, stats = self.validate_canvas_file(path)
                rel = path.relative_to(self.root).as_posix()
                results["canvases"][rel] = stats
                results["total_nodes"] += stats["nodes"]
                results["total_edges"] += stats["edges"]
                if not valid:
                    results["valid"] = False
                    results["errors"].extend([f"{rel}: {err}" for err in errors])

            elif path.suffix == ".md":
                valid, errors, links = self.validate_markdown_file(path)
                rel = path.relative_to(self.root).as_posix()
                results["markdown_files"][rel] = {"links": links}
                if not valid:
                    results["valid"] = False
                    results["errors"].extend([f"{rel}: {err}" for err in errors])

        return results

    def generate_manifest(self) -> Dict[str, str]:
        manifest = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_dir() or self.is_ignored(path):
                continue
            rel = path.relative_to(self.root).as_posix()
            hasher = hashlib.sha256()
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    hasher.update(chunk)
            manifest[rel] = hasher.hexdigest()
        return manifest

    def create_backup_archive(self, output_zip_path: str) -> str:
        out_path = Path(output_zip_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for path in sorted(self.root.rglob("*")):
                if path.is_dir() or self.is_ignored(path):
                    continue
                rel = path.relative_to(self.root)
                zipf.write(path, arcname=rel)

        return str(out_path)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Obsidian Vault Backup & Validator")
    parser.add_argument("--vault", default=".", help="Path to Obsidian vault root")
    parser.add_argument("--check", action="store_true", help="Validate vault integrity")
    parser.add_argument("--stats", action="store_true", help="Print vault statistics")
    parser.add_argument("--backup", metavar="OUTPUT_ZIP", help="Create zip backup of vault")
    parser.add_argument("--manifest", action="store_true", help="Print SHA-256 file manifest")

    args = parser.parse_args()
    validator = VaultValidator(args.vault)

    if args.check or args.stats or not any([args.check, args.stats, args.backup, args.manifest]):
        results = validator.run_full_validation()
        print(f"--- Obsidian Vault Audit ---")
        print(f"Vault Root: {validator.root}")
        print(f"Files Scanned: {results['total_files_scanned']}")
        print(f"Canvases: {len(results['canvases'])} ({results['total_nodes']} nodes, {results['total_edges']} edges)")
        print(f"Markdown Notes: {len(results['markdown_files'])}")
        print(f"Integrity Status: {'PASS' if results['valid'] else 'FAIL'}")

        if not results["valid"]:
            print("\nIntegrity Errors:")
            for err in results["errors"]:
                print(f"  - {err}")
            sys.exit(1)

    if args.manifest:
        manifest = validator.generate_manifest()
        print(json.dumps(manifest, indent=2))

    if args.backup:
        out_file = validator.create_backup_archive(args.backup)
        print(f"Backup successfully archived to: {out_file}")


if __name__ == "__main__":
    main()
