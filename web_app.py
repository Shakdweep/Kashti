#!/usr/bin/env python3
"""
RCS Filtering - Simple Web Interface
Upload files, filter against database, download clean Excel with only NEW numbers

Simple workflow:
    1. Upload CSV/Excel file
    2. System checks each number against database
    3. Download Excel file with only NEW numbers
    4. NEW numbers automatically added to database

"""

import os
import sys
from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, flash
from werkzeug.utils import secure_filename
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging
import hashlib
import io
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import json

# Import functions from the main RCS processor
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from simple_rcs import (
    create_database_connection, 
    extract_mobile_numbers, 
    clean_mobile_number,
    check_mobile_numbers_batch,
    add_new_numbers_to_db,
    OPTIMAL_BATCH_SIZE,
    MAX_PARALLEL_WORKERS
)

app = Flask(__name__)
app.secret_key = 'rcs_web_interface_2025_secret_key'
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max file size

# Configuration
UPLOAD_FOLDER = 'uploads'
OUTPUT_FOLDER = 'web_output'
ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls'}

# Create directories
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global variables for processing status
processing_status = {}
processing_lock = threading.Lock()

def allowed_file(filename):
    """Check if file extension is allowed"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def calculate_file_hash(file_content):
    """Calculate hash of file content"""
    return hashlib.md5(file_content).hexdigest()

def update_processing_status(task_id, status, message, progress=0, result=None):
    """Update processing status for real-time updates"""
    with processing_lock:
        processing_status[task_id] = {
            'status': status,  # 'processing', 'completed', 'error'
            'message': message,
            'progress': progress,
            'timestamp': datetime.now().isoformat(),
            'result': result
        }

def process_file_async(file_path, original_filename, task_id):
    """Process uploaded file asynchronously"""
    try:
        update_processing_status(task_id, 'processing', 'Connecting to database...', 10)
        
        # Create database connection
        engine = create_database_connection()
        
        update_processing_status(task_id, 'processing', 'Extracting mobile numbers...', 20)
        
        # Extract mobile numbers
        total_records, mobile_numbers = extract_mobile_numbers(str(file_path))
        
        if not mobile_numbers:
            update_processing_status(task_id, 'error', 'No valid mobile numbers found in file', 100)
            return
        
        update_processing_status(task_id, 'processing', f'Found {len(mobile_numbers)} numbers, checking database...', 40)
        
        # Check against database
        new_numbers, existing_numbers = check_mobile_numbers_batch(
            engine, mobile_numbers,
            batch_size=OPTIMAL_BATCH_SIZE,
            max_workers=MAX_PARALLEL_WORKERS
        )
        
        if not new_numbers:
            update_processing_status(task_id, 'completed', 'All numbers already exist in database', 100, {
                'total_numbers': len(mobile_numbers),
                'new_numbers': 0,
                'existing_numbers': len(existing_numbers),
                'download_file': None
            })
            return
        
        update_processing_status(task_id, 'processing', f'Creating Excel file with {len(new_numbers)} new numbers...', 70)
        
        # Create output file
        file_stem = Path(original_filename).stem
        date_prefix = datetime.now().strftime("%Y_%m_%d")
        output_filename = f"{date_prefix}_{file_stem}_new_numbers.xlsx"
        output_path = Path(OUTPUT_FOLDER) / output_filename
        
        # Export to Excel
        df = pd.DataFrame({'MobileNo': new_numbers})
        df.to_excel(str(output_path), index=False, engine='openpyxl')
        
        update_processing_status(task_id, 'processing', 'Updating database...', 85)
        
        # Add to database
        try:
            add_new_numbers_to_db(engine, new_numbers, original_filename)
            db_updated = True
        except Exception as e:
            logger.warning(f"Database update failed: {str(e)}")
            db_updated = False
        
        # Complete
        result = {
            'total_numbers': len(mobile_numbers),
            'new_numbers': len(new_numbers),
            'existing_numbers': len(existing_numbers),
            'download_file': output_filename,
            'db_updated': db_updated
        }
        
        update_processing_status(task_id, 'completed', 
            f'Done! {len(new_numbers)} new numbers ready for download.', 100, result)
        
    except Exception as e:
        logger.error(f"Processing failed: {str(e)}")
        update_processing_status(task_id, 'error', f'Processing failed: {str(e)}', 100)
    
    finally:
        # Cleanup uploaded file
        try:
            os.remove(file_path)
        except:
            pass

@app.route('/')
def index():
    """Main page"""
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    """Handle file upload"""
    if 'file' not in request.files:
        return jsonify({'error': 'No file selected'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file type. Please upload CSV or Excel files only.'}), 400
    
    try:
        # Save uploaded file
        filename = secure_filename(file.filename)
        file_content = file.read()
        
        # Create unique task ID
        task_id = hashlib.md5(f"{filename}{datetime.now().isoformat()}".encode()).hexdigest()[:12]
        
        # Save file temporarily
        temp_path = Path(UPLOAD_FOLDER) / f"{task_id}_{filename}"
        with open(temp_path, 'wb') as f:
            f.write(file_content)
        
        # Start processing in background
        thread = threading.Thread(
            target=process_file_async,
            args=(temp_path, filename, task_id)
        )
        thread.start()
        
        return jsonify({
            'task_id': task_id,
            'filename': filename,
            'message': 'File uploaded successfully. Processing started.'
        })
        
    except Exception as e:
        logger.error(f"Upload failed: {str(e)}")
        return jsonify({'error': f'Upload failed: {str(e)}'}), 500

@app.route('/status/<task_id>')
def get_status(task_id):
    """Get processing status"""
    with processing_lock:
        status = processing_status.get(task_id, {
            'status': 'not_found',
            'message': 'Task not found',
            'progress': 0
        })
    return jsonify(status)

@app.route('/download/<filename>')
def download_file(filename):
    """Download processed file"""
    try:
        file_path = Path(OUTPUT_FOLDER) / filename
        if not file_path.exists():
            return jsonify({'error': 'File not found'}), 404
        
        return send_file(
            str(file_path),
            as_attachment=True,
            download_name=filename,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
    except Exception as e:
        logger.error(f"Download failed: {str(e)}")
        return jsonify({'error': f'Download failed: {str(e)}'}), 500

@app.route('/database_status')
def database_status():
    """Get database status"""
    try:
        engine = create_database_connection()
        
        with engine.connect() as conn:
            # Get total numbers
            result = conn.execute(text("SELECT COUNT(*) FROM master_mobile_numbers WHERE is_active = TRUE"))
            total_numbers = result.fetchone()[0]
            
            # Get recent files
            result = conn.execute(text("""
                SELECT file_name, new_numbers_count, processed_at 
                FROM file_processing_log 
                ORDER BY processed_at DESC 
                LIMIT 10
            """))
            recent_files = [{
                'filename': row[0],
                'new_numbers': row[1],
                'processed_at': row[2].strftime('%Y-%m-%d %H:%M:%S')
            } for row in result.fetchall()]
        
        return jsonify({
            'total_numbers': total_numbers,
            'recent_files': recent_files
        })
        
    except Exception as e:
        logger.error(f"Database status failed: {str(e)}")
        return jsonify({'error': f'Database connection failed: {str(e)}'}), 500

if __name__ == '__main__':
    print("\n" + "="*50)
    print("🎯 RCS Filtering - Web Interface")
    print("="*50)
    print("Simple workflow:")
    print("1. Upload file → 2. Process → 3. Download clean Excel")
    print("\n🌐 Open browser: http://localhost:5000")
    print("⏹️  Press Ctrl+C to stop")
    print("="*50)
    
    app.run(debug=True, host='0.0.0.0', port=5000)