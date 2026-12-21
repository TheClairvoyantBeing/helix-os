"""
webui.py
--------
Simple web dashboard for monitoring KERNEL operations.

Start with:
    python webui.py

Then visit: http://localhost:5000

Features:
  - Real-time status of KERNEL operations
  - File statistics (counts, sizes by category)
  - Search interface
  - System resource monitoring
  - Log viewer
"""

import json
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from functools import lru_cache

from flask import Flask, render_template_string, jsonify, request
import psutil

from config import Config
from logger import get_logger
from utils import human_size, read_json, read_csv_dict

log = get_logger(__name__)

app = Flask(__name__)
app.config['JSON_SORT_KEYS'] = False


# ─── Templates ────────────────────────────────────────────────────────────────

DASHBOARD_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>KERNEL Dashboard</title>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: #0d1117;
            color: #c9d1d9;
            line-height: 1.6;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
        }
        header {
            background: #161b22;
            border-bottom: 1px solid #30363d;
            padding: 20px;
            margin: -20px -20px 20px -20px;
        }
        h1 { color: #58a6ff; font-size: 28px; }
        h2 { color: #58a6ff; font-size: 20px; margin-top: 20px; margin-bottom: 10px; }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 15px;
            margin-bottom: 20px;
        }
        .card {
            background: #161b22;
            border: 1px solid #30363d;
            border-radius: 6px;
            padding: 15px;
        }
        .stat-label { color: #8b949e; font-size: 12px; text-transform: uppercase; }
        .stat-value { font-size: 24px; font-weight: bold; color: #58a6ff; margin-top: 5px; }
        .status { padding: 8px 12px; border-radius: 4px; font-size: 12px; font-weight: 500; }
        .status.ok { background: #238636; color: #fff; }
        .status.warning { background: #9e6a03; color: #fff; }
        .status.error { background: #da3633; color: #fff; }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 10px;
        }
        th, td {
            padding: 10px;
            text-align: left;
            border-bottom: 1px solid #30363d;
        }
        th { background: #0d1117; font-weight: 600; }
        .btn {
            display: inline-block;
            padding: 8px 16px;
            background: #238636;
            color: white;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            text-decoration: none;
            font-size: 14px;
        }
        .btn:hover { background: #2ea043; }
        .refresh-time {
            color: #8b949e;
            font-size: 12px;
            margin-top: 10px;
        }
    </style>
</head>
<body>
    <header>
        <h1>🧠 KERNEL Dashboard</h1>
        <p>File organization pipeline monitoring</p>
    </header>
    
    <div class="container">
        <!-- System Stats -->
        <div class="grid" id="stats-grid">
            <div class="card">
                <div class="stat-label">Memory Usage</div>
                <div class="stat-value" id="memory">--</div>
            </div>
            <div class="card">
                <div class="stat-label">CPU Usage</div>
                <div class="stat-value" id="cpu">--</div>
            </div>
            <div class="card">
                <div class="stat-label">Ollama Status</div>
                <div id="ollama-status" class="status warning">Checking...</div>
            </div>
            <div class="card">
                <div class="stat-label">Index Status</div>
                <div id="index-status" class="status warning">Checking...</div>
            </div>
        </div>
        
        <!-- File Statistics -->
        <h2>📊 File Statistics</h2>
        <div class="grid" id="file-stats-grid">
            <div class="card">
                <div class="stat-label">Total Files</div>
                <div class="stat-value" id="total-files">--</div>
            </div>
            <div class="card">
                <div class="stat-label">Total Size</div>
                <div class="stat-value" id="total-size">--</div>
            </div>
            <div class="card">
                <div class="stat-label">Categories</div>
                <div class="stat-value" id="total-categories">--</div>
            </div>
        </div>
        
        <!-- Category Breakdown -->
        <h2>📁 By Category</h2>
        <table id="category-table">
            <thead>
                <tr>
                    <th>Category</th>
                    <th>Files</th>
                    <th>Size</th>
                    <th>%</th>
                </tr>
            </thead>
            <tbody id="category-tbody">
                <tr><td colspan="4">Loading...</td></tr>
            </tbody>
        </table>
        
        <!-- Search Interface -->
        <h2>🔍 Quick Search</h2>
        <div class="card">
            <input type="text" id="search-input" placeholder="Search files..." 
                   style="width: 100%; padding: 8px; border: 1px solid #30363d; 
                          background: #0d1117; color: #c9d1d9; border-radius: 4px;">
            <div id="search-results" style="margin-top: 10px;"></div>
        </div>
        
        <!-- Controls -->
        <h2>🎮 Controls</h2>
        <div class="card">
            <button class="btn" onclick="refreshData()">Refresh Now</button>
            <button class="btn" style="background: #1f6feb;" onclick="goToAuditor()">Run Auditor</button>
            <button class="btn" style="background: #1f6feb;" onclick="goToSearch()">Open Search</button>
            <div class="refresh-time" id="refresh-time">Auto-refreshing...</div>
        </div>
    </div>
    
    <script>
        async function refreshData() {
            try {
                // System stats
                const sysResp = await fetch('/api/system');
                const sys = await sysResp.json();
                document.getElementById('memory').textContent = sys.memory_mb.toFixed(1) + ' MB';
                document.getElementById('cpu').textContent = sys.cpu_percent.toFixed(1) + '%';
                
                // Status checks
                const statusResp = await fetch('/api/status');
                const status = await statusResp.json();
                updateStatus('ollama-status', status.ollama_ok);
                updateStatus('index-status', status.index_exists);
                
                // File stats
                const filesResp = await fetch('/api/files');
                const files = await filesResp.json();
                document.getElementById('total-files').textContent = files.total_files.toLocaleString();
                document.getElementById('total-size').textContent = files.total_size;
                document.getElementById('total-categories').textContent = files.total_categories;
                
                // Category breakdown
                const categoryBody = document.getElementById('category-tbody');
                categoryBody.innerHTML = '';
                if (files.by_category && files.by_category.length > 0) {
                    files.by_category.forEach(cat => {
                        const row = `<tr>
                            <td>${cat.category}</td>
                            <td>${cat.count.toLocaleString()}</td>
                            <td>${cat.size}</td>
                            <td>${cat.percent.toFixed(1)}%</td>
                        </tr>`;
                        categoryBody.innerHTML += row;
                    });
                }
                
                document.getElementById('refresh-time').textContent = 
                    'Last refresh: ' + new Date().toLocaleTimeString();
                
            } catch (error) {
                console.error('Error refreshing data:', error);
            }
        }
        
        function updateStatus(elementId, isOk) {
            const el = document.getElementById(elementId);
            if (isOk) {
                el.className = 'status ok';
                el.textContent = '✓ OK';
            } else {
                el.className = 'status error';
                el.textContent = '✗ Error';
            }
        }
        
        async function searchFiles() {
            const query = document.getElementById('search-input').value;
            if (!query) {
                document.getElementById('search-results').innerHTML = '';
                return;
            }
            
            try {
                const resp = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
                const results = await resp.json();
                const html = results.results
                    .slice(0, 5)
                    .map(r => `<div style="padding: 5px; border-bottom: 1px solid #30363d;">
                        <strong>${r.filename}</strong><br>
                        <small style="color: #8b949e;">${r.path}</small>
                    </div>`)
                    .join('');
                document.getElementById('search-results').innerHTML = html || 'No results';
            } catch (error) {
                console.error('Search error:', error);
            }
        }
        
        function goToAuditor() {
            alert('Run: python src/file_auditor.py');
        }
        
        function goToSearch() {
            alert('Run: python src/search.py');
        }
        
        // Search on input
        document.getElementById('search-input').addEventListener('input', debounce(searchFiles, 300));
        
        function debounce(fn, delay) {
            let timeoutId;
            return (...args) => {
                clearTimeout(timeoutId);
                timeoutId = setTimeout(() => fn(...args), delay);
            };
        }
        
        // Initial load and auto-refresh
        refreshData();
        setInterval(refreshData, 30000); // Every 30 seconds
    </script>
</body>
</html>
"""


# ─── Flask Routes ─────────────────────────────────────────────────────────────

@app.route('/')
def index():
    """Main dashboard."""
    return render_template_string(DASHBOARD_HTML)


@app.route('/api/system')
def api_system():
    """Get system stats."""
    process = psutil.Process()
    return jsonify({
        'memory_mb': process.memory_info().rss / 1024 / 1024,
        'cpu_percent': process.cpu_percent(interval=0.1),
    })


@app.route('/api/status')
def api_status():
    """Get system status."""
    from config import Config
    
    # Check Ollama
    ollama_ok = False
    try:
        import requests
        resp = requests.get(f"{Config.OLLAMA_URL.replace('/api/generate', '/api/tags')}", timeout=2)
        ollama_ok = resp.status_code == 200
    except Exception as exc:
        log.debug("Ollama status check failed: %s", exc)
    
    # Check index
    index_path = Path(Config.DB_FILE)
    index_exists = index_path.exists()
    
    return jsonify({
        'ollama_ok': ollama_ok,
        'index_exists': index_exists,
    })


@app.route('/api/files')
def api_files():
    """Get file statistics."""
    db_path = Path(Config.DB_FILE)
    
    if not db_path.exists():
        return jsonify({
            'total_files': 0,
            'total_size': '0 B',
            'total_categories': 0,
            'by_category': [],
        })
    
    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Total files
        cursor.execute("SELECT COUNT(*), SUM(size_bytes) FROM files")
        total_files, total_bytes = cursor.fetchone()
        total_files = total_files or 0
        total_bytes = total_bytes or 0
        
        # By category
        cursor.execute("""
            SELECT category, COUNT(*) as count, SUM(size_bytes) as size
            FROM files GROUP BY category ORDER BY count DESC LIMIT 10
        """)
        categories = cursor.fetchall()
        
        by_category = [
            {
                'category': cat[0] or 'Unknown',
                'count': cat[1],
                'size': human_size(cat[2] or 0),
                'percent': (cat[2] or 0) / total_bytes * 100 if total_bytes > 0 else 0,
            }
            for cat in categories
        ]
        
        conn.close()
        
        return jsonify({
            'total_files': total_files,
            'total_size': human_size(total_bytes),
            'total_categories': len(by_category),
            'by_category': by_category,
        })
    
    except Exception as e:
        log.error(f"Error getting file stats: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/search')
def api_search():
    """Search files."""
    query = request.args.get('q', '')
    
    if not query:
        return jsonify({'results': []})
    
    db_path = Path(Config.DB_FILE)
    if not db_path.exists():
        return jsonify({'results': []})
    
    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Simple full-text search
        cursor.execute("""
            SELECT filename, path, category FROM files 
            WHERE filename LIKE ? OR path LIKE ? OR category LIKE ?
            LIMIT 20
        """, (f'%{query}%', f'%{query}%', f'%{query}%'))
        
        results = [
            {'filename': row[0], 'path': row[1], 'category': row[2]}
            for row in cursor.fetchall()
        ]
        
        conn.close()
        return jsonify({'results': results})
    
    except Exception as e:
        log.error(f"Search error: {e}")
        return jsonify({'results': []})


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    print("""
    ╔════════════════════════════════════════╗
    ║  KERNEL Dashboard                      ║
    ║  http://localhost:5000                 ║
    ║                                        ║
    ║  Press Ctrl+C to stop                  ║
    ╚════════════════════════════════════════╝
    """)
    
    try:
        app.run(
            host='127.0.0.1',
            port=5000,
            debug=False,
            use_reloader=False,
        )
    except KeyboardInterrupt:
        log.info("Dashboard stopped")
