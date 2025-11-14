"""
RCS Mobile Number Checker - Database Comparison System
Checks CSV/Excel files against database and exports only NEW numbers to Excel

Usage:
    1. Copy your CSV/Excel files with MobileNo column to RCS folder
    2. Run: python simple_rcs.py
    3. Script checks each number against database
    4. Exports only NEW numbers (not in DB) to Excel in D:\\RCS\\output folder

Logic:
    - Reads all CSV/Excel files in RCS folder
    - For each MobileNo: checks if exists in database
    - If EXISTS: Skip (remove from output)
    - If NOT EXISTS: Include in output + add to database
    - Exports only NEW numbers to Excel file
    - 16-day auto-cleanup of old database entries
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging
import hashlib
import sys
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Database configuration
DATABASE_CONFIG = {
    "host": "65.20.85.76",
    "port": 5432,
    "user": "pluto_master",
    "password": "VnZd7mYH4ktRQSTIwQR6",
    "db": "pluto_analytics_db"
}

# Settings
ATTRIBUTION_DAYS = 16
COOLDOWN_DAYS = 15

# PERFORMANCE OPTIMIZATION SETTINGS (Max 100 server connections)
MAX_DB_CONNECTIONS = 80        # Use 80 of 100 server connections (20 buffer)
OPTIMAL_BATCH_SIZE = 3000      # Optimized batch size for better throughput  
MAX_PARALLEL_WORKERS = 25      # Max parallel database operations
DB_BATCH_SIZE = 7500           # Larger batches for database insertions

MOBILE_COLUMNS = [
    'mobile', 'phone', 'mobile_number', 'phone_number',
    'contact_number', 'cell_phone', 'mobile_no', 'phone_no',
    'msisdn', 'subscriber', 'number', 'contact', 'MobileNo'
]


def create_database_connection():
    """Create optimized database connection with connection pooling"""
    try:
        connection_string = (
            f"postgresql+psycopg2://{DATABASE_CONFIG['user']}:"
            f"{DATABASE_CONFIG['password']}@{DATABASE_CONFIG['host']}:"
            f"{DATABASE_CONFIG['port']}/{DATABASE_CONFIG['db']}"
        )
        
        # Optimized connection pool settings for max 100 server connections
        engine = create_engine(
            connection_string,
            # Connection Pool Settings (Max 80 connections, leaving 20 for buffer)
            pool_size=20,                    # Base connection pool size
            max_overflow=60,                 # Additional connections when needed (20+60=80 total)
            pool_timeout=30,                 # Wait time for connection from pool
            pool_recycle=1800,               # Recycle connections every 30 minutes
            pool_pre_ping=True,              # Validate connections before use
            # Performance optimizations
            connect_args={
                "connect_timeout": 10,
                "application_name": "RCS_Processor_Optimized"
            }
        )
        
        # Test connection
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        
        logger.info("SUCCESS: Optimized database connection established")
        logger.info("Connection Pool: 20 base + 60 overflow = 80 max connections")
        return engine
        
    except Exception as e:
        logger.error(f"ERROR: Database connection failed: {str(e)}")
        raise


def create_tables(engine):
    """Create necessary database tables"""
    try:
        with engine.connect() as conn:
            # Create master mobile numbers table for 16-day deduplication
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS master_mobile_numbers (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    mobile_number VARCHAR(20) NOT NULL UNIQUE,
                    first_added TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    source_files TEXT[],
                    is_active BOOLEAN DEFAULT TRUE
                );
            """))
            
            # Create file processing log
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS file_processing_log (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    file_name VARCHAR(255) NOT NULL,
                    file_hash VARCHAR(64) NOT NULL,
                    total_numbers INTEGER DEFAULT 0,
                    new_numbers_count INTEGER DEFAULT 0,
                    output_file_path TEXT,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """))
            
            # Create indexes
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_master_mobile_number ON master_mobile_numbers(mobile_number);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_master_first_added ON master_mobile_numbers(first_added);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_file_hash ON file_processing_log(file_hash);"))
            
            # Add missing columns if they don't exist (for existing databases)
            try:
                conn.execute(text("ALTER TABLE file_processing_log ADD COLUMN IF NOT EXISTS new_numbers_count INTEGER DEFAULT 0;"))
                conn.execute(text("ALTER TABLE file_processing_log ADD COLUMN IF NOT EXISTS output_file_path TEXT;"))
            except Exception:
                pass  # Columns might already exist
            
            conn.commit()
            logger.info("SUCCESS: Database tables verified/created")
            
    except Exception as e:
        logger.error(f"ERROR: Table creation failed: {str(e)}")
        raise


def cleanup_old_data(engine):
    """Remove mobile numbers older than 16 days from master table"""
    try:
        cleanup_date = datetime.now() - timedelta(days=ATTRIBUTION_DAYS)
        
        with engine.begin() as conn:
            # Remove old mobile numbers
            result = conn.execute(text("""
                DELETE FROM master_mobile_numbers 
                WHERE first_added < :cleanup_date
            """), {'cleanup_date': cleanup_date})
            
            removed_count = result.rowcount
            
            logger.info(f"Cleanup: Removed {removed_count} mobile numbers older than 16 days")
            return removed_count
            
    except Exception as e:
        logger.error(f"ERROR: Cleanup failed: {str(e)}")
        return 0


def calculate_file_hash(file_path):
    """Calculate file hash for duplicate detection"""
    hash_md5 = hashlib.md5()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()
    except Exception as e:
        logger.error(f"ERROR: Hash calculation failed: {str(e)}")
        raise


def check_file_processed(engine, file_hash):
    """Check if file already processed"""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("""
                SELECT COUNT(*) FROM file_processing_log WHERE file_hash = :file_hash
            """), {'file_hash': file_hash})
            return result.fetchone()[0] > 0
    except:
        return False


def log_processed_file(engine, file_name, file_hash, new_numbers_count, output_file_path):
    """Log that a file has been processed"""
    try:
        with engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO file_processing_log (file_name, file_hash, new_numbers_count, output_file_path)
                VALUES (:file_name, :file_hash, :new_numbers_count, :output_file_path)
            """), {
                'file_name': file_name,
                'file_hash': file_hash,
                'new_numbers_count': new_numbers_count,
                'output_file_path': str(output_file_path)
            })
            conn.commit()
            return True
    except Exception as e:
        print(f"WARNING: Could not log processed file: {str(e)}")
        return False


def extract_mobile_numbers(file_path):
    """Extract and clean mobile numbers from file"""
    try:
        # Read file based on extension
        file_ext = Path(file_path).suffix.lower()
        
        if file_ext == '.csv':
            df = pd.read_csv(file_path)
        elif file_ext in ['.xlsx', '.xls']:
            df = pd.read_excel(file_path)
        else:
            raise ValueError(f"Unsupported file format: {file_ext}")
        
        logger.info(f"Loaded {len(df)} records from file")
        
        # Find mobile columns
        mobile_cols = []
        for col in df.columns:
            if any(mobile_pattern.lower() in col.lower() for mobile_pattern in MOBILE_COLUMNS):
                mobile_cols.append(col)
        
        if not mobile_cols:
            # Fallback: look for any column with phone/mobile/contact
            for col in df.columns:
                if any(pattern in col.lower() for pattern in ['phone', 'mobile', 'contact', 'cell']):
                    mobile_cols.append(col)
        
        if not mobile_cols:
            raise ValueError("No mobile number columns found in file")
        
        logger.info(f"Found mobile columns: {mobile_cols}")
        
        # Extract and clean mobile numbers
        mobile_numbers = []
        total_raw_numbers = 0
        cleaned_count = 0
        
        for col in mobile_cols:
            for value in df[col].dropna():
                total_raw_numbers += 1
                cleaned = clean_mobile_number(str(value))
                if cleaned:
                    mobile_numbers.append(cleaned)
                    cleaned_count += 1
        
        # Remove duplicates
        unique_mobiles = list(set(mobile_numbers))
        rejected_count = total_raw_numbers - cleaned_count
        
        print(f"   Raw numbers found: {total_raw_numbers}")
        print(f"   Cleaned & valid: {cleaned_count}")
        print(f"   Rejected/Invalid: {rejected_count}")
        print(f"   Unique numbers: {len(unique_mobiles)} (after duplicate removal)")
        
        logger.info(f"Extracted {len(unique_mobiles)} unique mobile numbers from {total_raw_numbers} raw entries")
        
        return len(df), unique_mobiles
        
    except Exception as e:
        logger.error(f"ERROR: Mobile extraction failed: {str(e)}")
        raise


def clean_mobile_number(mobile):
    """Clean and validate mobile number - removes 91 prefix and standardizes format"""
    if pd.isna(mobile) or not mobile:
        return None
    
    # Clean formatting
    mobile_str = str(mobile).strip()
    mobile_str = mobile_str.replace('+', '').replace('-', '').replace('(', '').replace(')', '').replace(' ', '')
    
    # Remove non-digits (keep only numbers)
    mobile_str = ''.join(filter(str.isdigit, mobile_str))
    
    if not mobile_str:
        return None
    
    # Handle different formats and remove 91 prefix
    if len(mobile_str) == 12 and mobile_str.startswith('91'):
        # Remove 91 country code prefix
        mobile_str = mobile_str[2:]
    elif len(mobile_str) == 13 and mobile_str.startswith('091'):
        # Remove 091 prefix (sometimes used)
        mobile_str = mobile_str[3:]
    elif len(mobile_str) == 11 and mobile_str.startswith('0'):
        # Remove leading 0 (sometimes used in Indian numbers)
        mobile_str = mobile_str[1:]
    
    # Validate final 10-digit Indian mobile number
    if len(mobile_str) == 10 and mobile_str.isdigit():
        # Check if it starts with valid Indian mobile prefixes (6,7,8,9)
        if mobile_str[0] in ['6', '7', '8', '9']:
            return mobile_str
    
    return None


def check_mobile_exists(engine, mobile_number):
    """Check if mobile number already exists in master table (within 16 days)"""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("""
                SELECT COUNT(*) FROM master_mobile_numbers
                WHERE mobile_number = :mobile_number AND is_active = TRUE
            """), {'mobile_number': mobile_number})
            
            return result.fetchone()[0] > 0
            
    except Exception as e:
        logger.error(f"Mobile check failed for {mobile_number}: {str(e)}")
        return False


def check_batch_against_db(engine, batch, batch_num, total_batches):
    """Check a single batch of mobile numbers against database"""
    try:
        # Create a parameterized query for batch checking
        placeholders = ','.join([f':mobile_{j}' for j in range(len(batch))])
        query_params = {f'mobile_{j}': mobile for j, mobile in enumerate(batch)}
        
        with engine.connect() as conn:
            result = conn.execute(text(f"""
                SELECT mobile_number FROM master_mobile_numbers
                WHERE mobile_number IN ({placeholders}) AND is_active = TRUE
            """), query_params)
            
            batch_existing = {row[0] for row in result.fetchall()}
            print(f"      Batch {batch_num}/{total_batches}: Found {len(batch_existing)} existing numbers")
            return batch_existing
            
    except Exception as e:
        print(f"      Batch {batch_num} failed: {str(e)}")
        return set()


def check_mobile_numbers_batch(engine, mobile_numbers, batch_size=3000, max_workers=25):
    """Check multiple mobile numbers against database with OPTIMIZED parallel processing for max performance"""
    try:
        total_batches = (len(mobile_numbers) + batch_size - 1) // batch_size
        
        print(f"   Checking {len(mobile_numbers)} numbers against database...")
        print(f"   OPTIMIZED: Using {total_batches} batches of {batch_size} with {max_workers} parallel workers")
        print(f"   Connection usage: ~{max_workers} of 80 available connections")
        
        existing_numbers = set()
        
        # Process batches in parallel
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Create all batches
            batches = []
            futures = []
            
            for i in range(0, len(mobile_numbers), batch_size):
                batch = mobile_numbers[i:i + batch_size]
                batch_num = i // batch_size + 1
                
                # Submit batch for parallel processing
                future = executor.submit(check_batch_against_db, engine, batch, batch_num, total_batches)
                futures.append(future)
                batches.append(batch)
            
            # Collect results as they complete
            for future in futures:
                batch_existing = future.result()
                existing_numbers.update(batch_existing)
        
        # Separate new and existing numbers
        existing_list = [num for num in mobile_numbers if num in existing_numbers]
        new_list = [num for num in mobile_numbers if num not in existing_numbers]
        
        print(f"   Parallel check completed: {len(new_list)} new, {len(existing_list)} existing")
        
        return new_list, existing_list
        
    except Exception as e:
        logger.error(f"Parallel batch mobile check failed: {str(e)}")
        # Fallback to sequential checking
        print("   Falling back to sequential batch checking...")
        return check_mobile_numbers_batch_sequential(engine, mobile_numbers, batch_size)


def check_mobile_numbers_batch_sequential(engine, mobile_numbers, batch_size=5000):
    """Fallback sequential batch checking if parallel fails"""
    try:
        existing_numbers = set()
        total_batches = (len(mobile_numbers) + batch_size - 1) // batch_size
        
        print(f"   Sequential checking in {total_batches} batches...")
        
        # Process in batches sequentially
        for i in range(0, len(mobile_numbers), batch_size):
            batch = mobile_numbers[i:i + batch_size]
            batch_num = i // batch_size + 1
            
            # Create a parameterized query for batch checking
            placeholders = ','.join([f':mobile_{j}' for j in range(len(batch))])
            query_params = {f'mobile_{j}': mobile for j, mobile in enumerate(batch)}
            
            with engine.connect() as conn:
                result = conn.execute(text(f"""
                    SELECT mobile_number FROM master_mobile_numbers
                    WHERE mobile_number IN ({placeholders}) AND is_active = TRUE
                """), query_params)
                
                batch_existing = {row[0] for row in result.fetchall()}
                existing_numbers.update(batch_existing)
                
                print(f"      Batch {batch_num}/{total_batches}: Found {len(batch_existing)} existing numbers")
        
        # Separate new and existing numbers
        existing_list = [num for num in mobile_numbers if num in existing_numbers]
        new_list = [num for num in mobile_numbers if num not in existing_numbers]
        
        return new_list, existing_list
        
    except Exception as e:
        logger.error(f"Sequential batch check failed: {str(e)}")
        # Final fallback to individual checking
        print("   Falling back to individual number checking...")
        new_numbers = []
        existing_numbers = []
        
        for mobile in mobile_numbers:
            if check_mobile_exists(engine, mobile):
                existing_numbers.append(mobile)
            else:
                new_numbers.append(mobile)
        
        return new_numbers, existing_numbers








def process_single_file(engine, file_path, output_folder):
    """Process a single RCS file and create corresponding output Excel file"""
    try:
        print(f"Processing: {file_path.name}")
        print("-" * 50)
        
        # Extract mobile numbers from file
        total_records, mobile_numbers = extract_mobile_numbers(str(file_path))
        
        if not mobile_numbers:
            print(f"   No mobile numbers found in {file_path.name}")
            return False
        
        print(f"   Found {len(mobile_numbers)} mobile numbers")
        
        # Batch check numbers against database with OPTIMIZED settings
        print(f"   Checking against database...")
        new_numbers, existing_numbers = check_mobile_numbers_batch(
            engine, mobile_numbers, 
            batch_size=OPTIMAL_BATCH_SIZE, 
            max_workers=MAX_PARALLEL_WORKERS
        )
        
        print(f"   Result: {len(new_numbers)} NEW, {len(existing_numbers)} existing")
        
        if not new_numbers:
            print(f"   All numbers already exist in database - no output file created")
            return True
        
        # Create output file with same name as input file
        input_stem = file_path.stem  # filename without extension
        date_prefix = datetime.now().strftime("%Y_%m_%d")
        output_file = output_folder / f"{date_prefix}_{input_stem}_new_numbers.xlsx"
        
        print(f"   Creating Excel file: {output_file.name}")
        
        # Export Excel and Add to DB in parallel
        excel_success = False
        db_success = False
        
        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                # Submit both tasks
                excel_future = executor.submit(export_to_excel_parallel, new_numbers, output_file)
                db_future = executor.submit(add_to_db_parallel, engine, new_numbers, file_path.name)
                
                # Get results
                excel_success, excel_time = excel_future.result()
                db_success, db_time = db_future.result()
            
            print(f"   Excel export: {'SUCCESS' if excel_success else 'FAILED'}")
            print(f"   Database update: {'SUCCESS' if db_success else 'FAILED'}")
            
            if excel_success:
                print(f"   Output file: {str(output_file)}")
            
        except Exception as e:
            print(f"   ERROR in parallel processing: {str(e)}")
            # Fallback to sequential processing
            try:
                print(f"   Trying sequential processing...")
                excel_success, excel_time = export_to_excel_parallel(new_numbers, output_file)
                if excel_success:
                    db_success, db_time = add_to_db_parallel(engine, new_numbers, file_path.name)
                    print(f"   Sequential processing: Excel {'SUCCESS' if excel_success else 'FAILED'}, DB {'SUCCESS' if db_success else 'FAILED'}")
            except Exception as e2:
                print(f"   Sequential processing also failed: {str(e2)}")
        
        return excel_success
        
    except Exception as e:
        print(f"   ERROR: Failed to process {file_path.name} - {str(e)}")
        return False


def fast_scan_process():
    """Fast scan all files first, create Excel files, then update database"""
    try:
        rcs_folder = Path(__file__).parent  # Current script directory (RCS folder)
        
        # Find all CSV and Excel files (including subdirectories)
        data_files = []
        data_files.extend(list(rcs_folder.rglob("*.csv")))
        data_files.extend(list(rcs_folder.rglob("*.xlsx")))
        data_files.extend(list(rcs_folder.rglob("*.xls")))
        
        # Remove duplicates (in case of overlapping patterns)
        data_files = list(set(data_files))
        
        # Filter out output files (generated by the script) and virtual environment files
        data_files = [f for f in data_files if not any(
            pattern in str(f).lower() for pattern in [
                'new_numbers', 'output', '_processed', '_new_numbers_', '.venv', '__pycache__'
            ]
        )]
        
        if not data_files:
            print("ERROR: No CSV or Excel files found in RCS folder")
            print("Please copy your RCS data files to the RCS folder and try again")
            return False
        
        print(f"Found {len(data_files)} RCS data file(s) to process:")
        print(f"SUPPORTED FORMATS: CSV (.csv), Excel (.xlsx, .xls)")
        print(f"OUTPUT FORMAT: Always Excel (.xlsx) with only NEW numbers")
        for i, file in enumerate(data_files, 1):
            file_type = "CSV" if file.suffix.lower() == ".csv" else "Excel"
            print(f"   {i}. {file.name} ({file_type})")
        
        # Setup database
        print(f"\nSetting up database connection...")
        engine = create_database_connection()
        create_tables(engine)
        
        # Cleanup old data first (16+ days)
        print(f"Cleaning up mobile numbers older than 16 days...")
        removed_count = cleanup_old_data(engine)
        print(f"Removed {removed_count} old numbers from database")
        
        # Create output folder
        output_folder = Path("D:/RCS/output")
        output_folder.mkdir(parents=True, exist_ok=True)
        print(f"Output folder: {str(output_folder)}")
        
        # ========================================
        # PHASE 1: FAST SCAN - ALL FILES AT ONCE
        # ========================================
        print(f"\n" + "=" * 70)
        print("PHASE 1: FAST SCAN - Creating ALL Excel files for RCS timing")
        print("=" * 70)
        
        all_results = []
        phase1_start = time.time()
        
        for i, file_path in enumerate(data_files, 1):
            print(f"\nScanning {i}/{len(data_files)}: {file_path.name}")
            
            # Calculate file hash for resume capability
            file_hash = calculate_file_hash(file_path)
            if not file_hash:
                print("   ERROR: Could not calculate file hash, skipping")
                continue
            
            # Check if file already processed (RESUME CAPABILITY)
            if check_file_processed(engine, file_hash):
                print("   ALREADY PROCESSED - Skipping (resume capability)")
                print("   If you want to reprocess, delete the file_processing_log entry")
                continue
            
            file_start = time.time()
            
            try:
                # Extract mobile numbers
                total_records, mobile_numbers = extract_mobile_numbers(str(file_path))
                
                if not mobile_numbers:
                    print("   No valid mobile numbers found")
                    continue
                
                # OPTIMIZED parallel check against database  
                new_numbers, existing_numbers = check_mobile_numbers_batch(
                    engine, mobile_numbers, 
                    batch_size=OPTIMAL_BATCH_SIZE, 
                    max_workers=MAX_PARALLEL_WORKERS
                )
                
                print(f"   Found: {len(new_numbers)} new, {len(existing_numbers)} existing")
                
                if new_numbers:
                    # Create Excel file immediately (same name as input)
                    file_stem = file_path.stem
                    date_prefix = datetime.now().strftime("%Y_%m_%d")
                    output_file = output_folder / f"{date_prefix}_{file_stem}_new_numbers.xlsx"
                    
                    # Export to Excel NOW (no waiting)
                    print(f"   Creating Excel: {output_file.name}")
                    export_success, export_time = export_to_excel_parallel(new_numbers, output_file)
                    
                    if export_success:
                        file_time = time.time() - file_start
                        print(f"   *** EXCEL READY in {file_time:.1f}s: {output_file.name} ***")
                        print(f"   *** USE FOR RCS NOW - {len(new_numbers)} numbers ***")
                        
                        # Log successful processing for resume capability
                        log_processed_file(engine, file_path.name, file_hash, len(new_numbers), output_file)
                        print(f"   LOGGED for resume capability")
                        
                        all_results.append({
                            'file_name': file_path.name,
                            'new_numbers': new_numbers,
                            'output_file': output_file,
                            'success': True
                        })
                    else:
                        print(f"   ERROR: Excel creation failed")
                        all_results.append({
                            'file_name': file_path.name,
                            'new_numbers': new_numbers,
                            'output_file': output_file,
                            'success': False
                        })
                else:
                    print(f"   No new numbers - all exist in database")
                    # Log that file was processed (even with 0 new numbers) for resume capability
                    log_processed_file(engine, file_path.name, file_hash, 0, "no_new_numbers")
                    print(f"   LOGGED for resume capability (0 new numbers)")
                    
            except Exception as e:
                print(f"   ERROR processing {file_path.name}: {str(e)}")
                continue
        
        phase1_time = time.time() - phase1_start
        successful_exports = len([r for r in all_results if r['success']])
        files_processed = len(all_results)  # Files actually processed (not skipped)
        files_skipped = len(data_files) - files_processed  # Files skipped due to resume
        
        print(f"\n" + "=" * 70)
        print("PHASE 1 COMPLETED - ALL EXCEL FILES READY!")
        print("=" * 70)
        print(f"Total scan time: {phase1_time:.2f} seconds")
        print(f"Files found: {len(data_files)}")
        print(f"Files processed: {files_processed}")
        print(f"Files skipped (already done): {files_skipped}")
        print(f"Excel files created: {successful_exports}")
        print(f"Location: D:/RCS/output/")
        print(f"\n*** ALL EXCEL FILES ARE READY FOR RCS CAMPAIGNS! ***")
        
        # Show all created files
        if successful_exports > 0:
            print(f"\nCreated Excel files:")
            for i, result in enumerate([r for r in all_results if r['success']], 1):
                print(f"   {i}. {result['output_file'].name} ({len(result['new_numbers'])} numbers)")
        
        # ========================================
        # PHASE 2: DATABASE UPDATES (Background)
        # ========================================
        print(f"\n" + "=" * 70)
        print("PHASE 2: DATABASE UPDATES (Background processing)")
        print("=" * 70)
        
        # Collect all new numbers for batch database update
        all_new_numbers = []
        for result in all_results:
            if result['success']:
                all_new_numbers.extend(result['new_numbers'])
        
        # Remove duplicates across files (same number might be "new" in multiple files)
        if all_new_numbers:
            original_count = len(all_new_numbers)
            all_new_numbers = list(set(all_new_numbers))  # Remove duplicates
            duplicate_count = original_count - len(all_new_numbers)
            
            print(f"Collected {original_count} new numbers from all files")
            if duplicate_count > 0:
                print(f"Removed {duplicate_count} cross-file duplicates")
            print(f"Adding {len(all_new_numbers)} unique numbers to database...")
            
            try:
                db_start = time.time()
                add_new_numbers_to_db(engine, all_new_numbers, "batch_all_files")
                db_time = time.time() - db_start
                print(f"Database update completed in {db_time:.2f} seconds")
            except Exception as e:
                print(f"WARNING: Database update failed - {str(e)}")
                print("Your Excel files are still valid, but numbers may appear as new in future runs")
        else:
            print("No new numbers to add to database")
        
        # Final summary  
        print(f"\n" + "=" * 70)
        print("*** DAILY RCS PROCESSING COMPLETED ***")
        print("=" * 70)
        print(f"Total processing time: {time.time() - phase1_start:.2f} seconds")
        print(f"Excel files ready: {successful_exports}")
        print(f"New numbers processed: {len(all_new_numbers)}")
        print(f"Output folder: D:/RCS/output/")
        print(f"")
        print(f"DAILY WORKFLOW SUMMARY:")
        print(f"- Input: CSV/Excel files from D:/RCS/ folder")
        print(f"- Output: Clean Excel files with ONLY new numbers")
        print(f"- Database: Updated with {len(all_new_numbers)} new numbers")
        print(f"- Duplicates: Automatically removed (16-day history)")
        print(f"")
        print(f"*** Tomorrow: Drop new files in RCS folder and run again! ***")
        
        return True
        
    except Exception as e:
        print(f"ERROR: Processing failed - {str(e)}")
        import traceback
        traceback.print_exc()
        return False


def add_new_numbers_to_db(engine, mobile_numbers, file_name, batch_size=None):
    """Add new mobile numbers to database with OPTIMIZED batch processing"""
    if not mobile_numbers:
        return
    
    # Use optimized batch size if not specified
    if batch_size is None:
        batch_size = DB_BATCH_SIZE
        
    try:
        current_time = datetime.now()
        total_added = 0
        total_batches = (len(mobile_numbers) + batch_size - 1) // batch_size
        
        print(f"   [DB] OPTIMIZED: Adding {len(mobile_numbers)} numbers in {total_batches} batches of {batch_size}...")
        
        # Process in optimized larger batches
        for i in range(0, len(mobile_numbers), batch_size):
            batch = mobile_numbers[i:i + batch_size]
            batch_num = i // batch_size + 1
            
            with engine.begin() as conn:
                master_records = []
                for mobile in batch:
                    master_records.append({
                        'mobile_number': mobile,
                        'first_added': current_time,
                        'last_updated': current_time,
                        'source_files': [file_name],
                        'is_active': True
                    })
                
                if master_records:
                    # Use ON CONFLICT to safely handle any remaining duplicates
                    result = conn.execute(text("""
                        INSERT INTO master_mobile_numbers (mobile_number, first_added, last_updated, source_files, is_active)
                        VALUES (:mobile_number, :first_added, :last_updated, :source_files, :is_active)
                        ON CONFLICT (mobile_number) DO NOTHING
                        RETURNING mobile_number
                    """), master_records)
                    
                    actually_inserted = result.rowcount
                    skipped_duplicates = len(master_records) - actually_inserted
                    total_added += actually_inserted
                    
                    print(f"      [DB] Batch {batch_num}/{total_batches}: Inserted {actually_inserted}, Skipped {skipped_duplicates} duplicates")
        
        print(f"   [DB] SUCCESS: Added {total_added} numbers to database in {total_batches} batches")
        logger.info(f"Successfully added {total_added} new numbers to database from {file_name} in {total_batches} batches")
        
    except Exception as e:
        print(f"   [DB] ERROR: Failed to add numbers to database - {str(e)}")
        logger.error(f"Failed to add numbers to database: {str(e)}")
        raise


def export_to_excel_parallel(mobile_numbers, output_file):
    """Export mobile numbers to Excel in a separate thread"""
    try:
        print(f"[EXCEL] Starting export of {len(mobile_numbers)} numbers...")
        start_time = time.time()
        
        # Create DataFrame and export to Excel
        df = pd.DataFrame({'MobileNo': mobile_numbers})
        df.to_excel(str(output_file), index=False, engine='openpyxl')
        
        export_time = time.time() - start_time
        print(f"[EXCEL] SUCCESS: Export completed in {export_time:.2f} seconds")
        print(f"[EXCEL] File: {output_file.name}")
        print(f"[EXCEL] Path: {str(output_file)}")
        
        return True, export_time
        
    except Exception as e:
        print(f"[EXCEL] ERROR: Export failed - {str(e)}")
        logger.error(f"Excel export failed: {str(e)}")
        return False, 0


def add_to_db_parallel(engine, mobile_numbers, file_name):
    """Add mobile numbers to database in a separate thread"""
    try:
        start_time = time.time()
        add_new_numbers_to_db(engine, mobile_numbers, file_name)
        insert_time = time.time() - start_time
        print(f"[DB] Total insertion time: {insert_time:.2f} seconds")
        return True, insert_time
        
    except Exception as e:
        print(f"[DB] ERROR: Database insertion failed - {str(e)}")
        return False, 0


def main():
    """Main entry point - OPTIMIZED for maximum performance with 100 connection limit"""
    print("RCS File Processor - OPTIMIZED HIGH PERFORMANCE MODE")
    print("=" * 65)
    print("STRATEGY: Scan all files -> Create Excel files FAST -> Update database later")
    print("Output: Excel files in D:\\RCS\\output (one per input file)")
    print("")
    print("PERFORMANCE OPTIMIZATIONS:")
    print(f"- Database Connections: {MAX_DB_CONNECTIONS} max (of 100 server limit)")
    print(f"- Parallel Workers: {MAX_PARALLEL_WORKERS} concurrent database operations")
    print(f"- Batch Size: {OPTIMAL_BATCH_SIZE} numbers per batch (optimized)")
    print(f"- DB Insert Batch: {DB_BATCH_SIZE} numbers per database insert")
    print("- Connection Pool: 20 base + 60 overflow with auto-recycling")
    print("=" * 65)
    
    success = fast_scan_process()
    
    if success:
        print("\n*** SUCCESS: All Excel files ready for RCS campaigns! ***")
    else:
        print("\nProcessing failed. Check the logs above for details.")


def reset_processing_log(engine):
    """Reset the processing log - USE WITH CAUTION! This will make all files reprocess."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT COUNT(*) FROM file_processing_log"))
            count = result.fetchone()[0]
            
            response = input(f"This will delete {count} processing records. Type 'YES' to confirm: ")
            if response.upper() == 'YES':
                conn.execute(text("DELETE FROM file_processing_log"))
                conn.commit()
                print(f"Deleted {count} processing records. All files will be reprocessed next run.")
                return True
            else:
                print("Reset cancelled.")
                return False
    except Exception as e:
        print(f"Error resetting log: {str(e)}")
        return False


def test_mobile_cleaning():
    """Test mobile number cleaning function"""
    print("\n" + "=" * 60)
    print("TESTING MOBILE NUMBER CLEANING")
    print("=" * 60)
    
    test_numbers = [
        "919876543210",    # With 91 prefix
        "9876543210",      # Standard 10-digit
        "09876543210",     # With leading 0
        "+919876543210",   # With +91
        "91-9876-543-210", # With 91 and formatting
        "8765432109",      # Valid 10-digit starting with 8
        "7654321098",      # Valid 10-digit starting with 7
        "6543210987",      # Valid 10-digit starting with 6
        "5432109876",      # Invalid (starts with 5)
        "123456789",       # Too short
        "98765432109",     # Too long
        "abc9876543210",   # With letters
        "",                # Empty
        "91123456789",     # 91 prefix but invalid number (starts with 1)
    ]
    
    for i, test_num in enumerate(test_numbers, 1):
        cleaned = clean_mobile_number(test_num)
        status = "VALID" if cleaned else "REJECTED"
        print(f"{i:2d}. '{test_num}' -> '{cleaned}' ({status})")
    
    print("\nCleaning Rules:")
    print("- Removes +91, 91, 091 prefixes")
    print("- Removes all formatting (spaces, dashes, brackets)")
    print("- Accepts only 10-digit numbers starting with 6,7,8,9")
    print("- Rejects numbers starting with 1,2,3,4,5 (invalid Indian mobile)")
    print("=" * 60)


def show_database_status(engine):
    """Show current database status and processed files"""
    try:
        print("\n" + "=" * 60)
        print("DATABASE STATUS")
        print("=" * 60)
        
        with engine.connect() as conn:
            # Show total mobile numbers in database
            result = conn.execute(text("SELECT COUNT(*) FROM master_mobile_numbers WHERE is_active = TRUE"))
            total_mobiles = result.fetchone()[0]
            
            # Show processed files
            result = conn.execute(text("""
                SELECT file_name, new_numbers_count, processed_at 
                FROM file_processing_log 
                ORDER BY processed_at DESC
            """))
            processed_files = result.fetchall()
            
            print(f"Total mobile numbers in database: {total_mobiles}")
            print(f"Processed files: {len(processed_files)}")
            print()
            
            if processed_files:
                print("Recently processed files:")
                for i, (file_name, new_count, processed_at) in enumerate(processed_files[:10], 1):
                    print(f"  {i}. {file_name} - {new_count} new numbers - {processed_at}")
            
            # Show oldest and newest entries
            result = conn.execute(text("""
                SELECT MIN(first_added), MAX(first_added) 
                FROM master_mobile_numbers 
                WHERE is_active = TRUE
            """))
            min_date, max_date = result.fetchone()
            
            if min_date:
                print(f"\nOldest entry: {min_date}")
                print(f"Newest entry: {max_date}")
            
        print("=" * 60)
        
    except Exception as e:
        print(f"ERROR: Could not retrieve database status: {str(e)}")


def force_reprocess_file(engine, file_path):
    """Force reprocess a file by removing it from processing log"""
    try:
        file_hash = calculate_file_hash(file_path)
        
        with engine.connect() as conn:
            result = conn.execute(text("""
                DELETE FROM file_processing_log WHERE file_hash = :file_hash
            """), {'file_hash': file_hash})
            
            deleted_count = result.rowcount
            conn.commit()
            
            if deleted_count > 0:
                print(f"Removed {file_path.name} from processing log - will be reprocessed next run")
                return True
            else:
                print(f"{file_path.name} was not in processing log")
                return False
                
    except Exception as e:
        print(f"ERROR: Could not force reprocess: {str(e)}")
        return False


if __name__ == "__main__":
    import sys
    
    # Check for command line arguments
    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        
        if command == "status":
            # Show database status
            try:
                engine = create_database_connection()
                show_database_status(engine)
            except Exception as e:
                print(f"ERROR: Could not connect to database: {str(e)}")
            sys.exit()
            
        elif command == "reset":
            # Reset processing log
            try:
                engine = create_database_connection()
                reset_processing_log(engine)
            except Exception as e:
                print(f"ERROR: Could not connect to database: {str(e)}")
            sys.exit()
            
        elif command == "force" and len(sys.argv) > 2:
            # Force reprocess specific file
            file_name = sys.argv[2]
            try:
                engine = create_database_connection()
                file_path = Path(file_name)
                if file_path.exists():
                    force_reprocess_file(engine, file_path)
                else:
                    print(f"ERROR: File {file_name} not found")
            except Exception as e:
                print(f"ERROR: Could not force reprocess: {str(e)}")
            sys.exit()
            
        elif command == "help":
            print("\nRCS Processor Commands:")
            print("python simple_rcs.py           - Normal processing")
            print("python simple_rcs.py status    - Show database status")
            print("python simple_rcs.py reset     - Reset processing log (reprocess all files)")
            print("python simple_rcs.py force <filename> - Force reprocess specific file")
            print("python simple_rcs.py help      - Show this help")
            sys.exit()
            
        else:
            print(f"Unknown command: {command}")
            print("Use 'python simple_rcs.py help' for available commands")
            sys.exit()
    
    # Uncomment next line to test mobile cleaning
    # test_mobile_cleaning()
    main()