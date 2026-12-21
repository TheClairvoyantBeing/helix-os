import os
import mailbox
import shutil
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
import logging

# Optional dependency for PST
try:
    import pypff
    PST_SUPPORT = True
except ImportError:
    PST_SUPPORT = False

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

def clean_filename(s):
    """Remove invalid characters and fix multi-line/encoded strings."""
    if not s:
        return "No_Subject"
    
    # Decode header if encoded
    from email.header import decode_header
    try:
        decoded = decode_header(s)
        parts = []
        for content, charset in decoded:
            if isinstance(content, bytes):
                parts.append(content.decode(charset or 'utf-8', errors='replace'))
            else:
                parts.append(content)
        s = "".join(parts)
    except Exception:
        pass

    # Remove newlines and tabs
    s = s.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    
    # Remove invalid characters for Windows/Linux filenames
    s = re.sub(r'[\\/*?:"<>|]', "", s)
    
    # Collapse multiple spaces and strip
    s = re.sub(r'\s+', " ", s).strip()
    
    return s[:100]

def extract_body(message):
    """Extract plain text body from an email message."""
    body = ""
    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition"))
            if content_type == "text/plain" and "attachment" not in content_disposition:
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body += payload.decode(errors='replace')
                except Exception as e:
                    logging.warning(f"Failed to decode part: {e}")
    else:
        try:
            payload = message.get_payload(decode=True)
            if payload:
                body = payload.decode(errors='replace')
        except Exception as e:
            logging.warning(f"Failed to decode message: {e}")
    return body

def save_as_markdown(output_dir, metadata, body):
    """Save email content as a markdown file."""
    date_str = metadata.get('Date', 'Unknown_Date')
    subject = metadata.get('Subject', 'No_Subject')
    
    # Create a unique filename
    safe_subject = clean_filename(subject) or "No_Subject"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    filename = f"{safe_subject}_{timestamp}.md"
    
    filepath = os.path.join(output_dir, filename)
    
    content = f"""---
From: {metadata.get('From', 'Unknown')}
To: {metadata.get('To', 'Unknown')}
Date: {date_str}
Subject: {subject}
---

# {subject}

{body}
"""
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)

def process_mbox(file_path, output_dir):
    """Process a .mbox file (Google Takeout)."""
    logging.info(f"Processing MBOX: {file_path}")
    mbox = mailbox.mbox(file_path)
    count = 0
    for message in mbox:
        try:
            metadata = {
                'From': message['from'],
                'To': message['to'],
                'Date': message['date'],
                'Subject': message['subject']
            }
            body = extract_body(message)
            save_as_markdown(output_dir, metadata, body)
            count += 1
            if count % 100 == 0:
                logging.info(f"  Extracted {count} emails...")
        except Exception as e:
            logging.error(f"Error processing email {count}: {e}")
    logging.info(f"Finished MBOX. Total: {count}")

def process_pst(file_path, output_dir):
    """Process a .pst file (Outlook)."""
    if not PST_SUPPORT:
        logging.error("PST support missing. Install with 'pip install libpff-python'")
        return

    logging.info(f"Processing PST: {file_path}")
    pst = pypff.open(file_path)
    root = pst.get_root_folder()
    
    count = [0] # Use list for closure
    
    max_depth = 32
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        if depth > max_depth:
            logging.warning("Skipping PST folder beyond max_depth=%d", max_depth)
            continue

        for message in folder.sub_messages:
            try:
                metadata = {
                    'From': message.sender_name,
                    'To': message.display_to, # Approximation
                    'Date': message.delivery_time.strftime("%Y-%m-%d %H:%M:%S") if message.delivery_time else "Unknown",
                    'Subject': message.subject
                }
                body = message.plain_text_body.decode('utf-8', errors='replace') if message.plain_text_body else ""
                save_as_markdown(output_dir, metadata, body)
                count[0] += 1
                if count[0] % 100 == 0:
                    logging.info(f"  Extracted {count[0]} emails...")
            except Exception as e:
                logging.error(f"Error processing PST email: {e}")

        for sub_folder in reversed(list(folder.sub_folders)):
            stack.append((sub_folder, depth + 1))

    logging.info(f"Finished PST. Total: {count[0]}")

def process_zip(file_path, output_dir):
    """Extract and process mbox files from a zip archive."""
    logging.info(f"Processing ZIP: {file_path}")
    temp_extract = os.path.join(output_dir, "_temp_extract")
    if not os.path.exists(temp_extract):
        os.makedirs(temp_extract)
    
    import zipfile
    with zipfile.ZipFile(file_path, 'r') as zip_ref:
        # Only extract .mbox or .pst files
        for member in zip_ref.namelist():
            if member.endswith(".mbox") or member.endswith(".pst"):
                logging.info(f"  Extracting {member}...")
                zip_ref.extract(member, temp_extract)
                
                # Process the extracted file
                extracted_path = os.path.join(temp_extract, member)
                if member.endswith(".mbox"):
                    process_mbox(extracted_path, output_dir)
                elif member.endswith(".pst"):
                    process_pst(extracted_path, output_dir)
    
    # Clean up temp folder
    shutil.rmtree(temp_extract)

def main():
    # Try to find files in current dir or theVoid
    search_paths = [".", "raw_emails", "../theVoid", "../../theVoid"]
    output_dir = "emails_extracted"
    
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
    
    found_any = False
    for path in search_paths:
        if not os.path.exists(path):
            continue
            
        for filename in os.listdir(path):
            file_path = os.path.join(path, filename)
            if filename.endswith(".zip"):
                process_zip(file_path, output_dir)
                found_any = True
            elif filename.endswith(".mbox"):
                process_mbox(file_path, output_dir)
                found_any = True
            elif filename.endswith(".pst"):
                process_pst(file_path, output_dir)
                found_any = True
                
    if not found_any:
        logging.error("No email files (.zip, .mbox, .pst) found in search paths.")
        logging.info("Please place your files in 'raw_emails' or the project root.")

if __name__ == "__main__":
    main()
