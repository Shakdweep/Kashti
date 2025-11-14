# RCS Database Schema Documentation

## Overview
This document describes the database schema used by the RCS processor to store mobile data and track RCS sending with attribution period logic.

## Tables

### 1. rcs_data
Main table for storing processed RCS data with mobile numbers and timestamps.

```sql
CREATE TABLE rcs_data (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mobile_number VARCHAR(20) NOT NULL,
    file_hash VARCHAR(64) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    rcs_sent_at TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE,
    additional_data JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Columns:**
- `id`: Unique identifier (UUID)
- `mobile_number`: The mobile/phone number extracted from RCS file
- `file_hash`: MD5 hash of the source file (for duplicate detection)
- `file_name`: Name of the processed RCS file
- `processed_at`: When the record was processed
- `rcs_sent_at`: When RCS was sent (NULL if filtered by attribution period)
- `is_active`: TRUE if eligible for RCS, FALSE if filtered
- `additional_data`: JSON field for storing extra data from the file
- `created_at`: Record creation timestamp
- `updated_at`: Record update timestamp

**Indexes:**
- `idx_rcs_mobile_number` on `mobile_number`
- `idx_rcs_file_hash` on `file_hash`

### 2. rcs_send_history
Table for tracking RCS send history to enforce attribution period rules.

```sql
CREATE TABLE rcs_send_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mobile_number VARCHAR(20) NOT NULL,
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    file_name VARCHAR(255),
    status VARCHAR(50) DEFAULT 'sent',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Columns:**
- `id`: Unique identifier (UUID)
- `mobile_number`: The mobile number that received RCS
- `sent_at`: Timestamp when RCS was sent
- `file_name`: Source file name
- `status`: Send status (sent, failed, etc.)
- `created_at`: Record creation timestamp

**Indexes:**
- `idx_rcs_history_mobile_sent` on `(mobile_number, sent_at)`

## Attribution Period Logic & Data Management

### Rules
1. **Attribution Period**: 16 days total
2. **Cooldown Period**: Cannot send RCS to the same mobile number twice within 15 days
3. **Duplicate File Prevention**: Same file (by hash) cannot be processed twice
4. **Automatic Cleanup**: Old data (16+ days) is automatically removed to prevent database bloat

### How it works
1. **Automatic Cleanup** (runs before file processing):
   - Removes records older than 16 days from both tables
   - Keeps database lean and efficient
   - Can be disabled by setting `auto_cleanup=False`

2. **File Processing**:
   - Check if file hash already exists (prevent duplicate processing)
   - For each mobile number, check `rcs_send_history`
   - If mobile number received RCS in last 15 days, mark as `is_active = FALSE`
   - If mobile number is eligible, send RCS and record in history

3. **After Processing**:
   - Returns list of eligible mobile numbers in the result
   - Can export eligible numbers to CSV file
   - Provides detailed statistics

### Queries

#### Check if mobile can receive RCS
```sql
SELECT COUNT(*) 
FROM rcs_send_history 
WHERE mobile_number = '1234567890' 
AND sent_at > NOW() - INTERVAL '15 days';
```

#### Get processing statistics
```sql
-- Total processed records
SELECT COUNT(*) FROM rcs_data;

-- Eligible for RCS
SELECT COUNT(*) FROM rcs_data WHERE is_active = TRUE;

-- Filtered by attribution period
SELECT COUNT(*) FROM rcs_data WHERE is_active = FALSE;
```

## Data Flow

1. **File Upload**: RCS file (CSV/Excel) is provided
2. **File Validation**: Check file hash for duplicates
3. **Data Extraction**: Extract mobile columns only
4. **Mobile Cleaning**: Clean and validate mobile numbers
5. **Attribution Check**: Check 15-day cooldown for each mobile
6. **Database Storage**: Store in `rcs_data` table
7. **History Recording**: Record eligible sends in `rcs_send_history`

## File Processing Features

### Supported File Formats
- CSV files (.csv)
- Excel files (.xlsx, .xls)

### Mobile Column Detection
The system automatically detects mobile number columns by looking for:
- mobile, phone, mobile_number, phone_number
- contact_number, cell_phone, mobile_no, phone_no
- msisdn, subscriber, number, contact

### Data Cleaning
- Removes formatting characters: +, -, (, ), spaces
- Validates minimum length (10 digits)
- Ensures numeric values only
- Removes duplicates within the same file

## Usage Examples

### Process Single File (with auto cleanup)
```python
from rcs_processor import RCSProcessor

processor = RCSProcessor(database_config)
result = processor.process_rcs_file("rcs_data.csv")  # auto_cleanup=True by default

# Result includes eligible mobile numbers
eligible_numbers = result['eligible_mobile_numbers']
print(f"Eligible numbers: {eligible_numbers}")
```

### Manual Cleanup
```python
# Clean up old data (older than 16 days)
cleanup_results = processor.cleanup_old_data()
print(f"Removed {cleanup_results['rcs_data_removed']} old records")
```

### Export Eligible Numbers
```python
# Export current eligible numbers to CSV
export_result = processor.export_eligible_numbers_to_file("eligible_numbers.csv")
```

### Get Current Eligible Numbers
```python
# Get list of eligible mobile numbers
eligible_numbers = processor.get_eligible_mobile_numbers(limit=100)
```

### Complete Workflow
```python
# Use the utility script for complete workflow
# This will: cleanup old data + process file + export eligible numbers
from rcs_utility import cleanup_and_process
cleanup_and_process("new_rcs_file.csv")
```

### Process Directory
```python
results = processor.process_directory("d:/RCS")
```

### Get Statistics
```python
stats = processor.get_processing_stats()
```

## Error Handling

The system handles various error scenarios:
- File not found
- Unsupported file formats
- Database connection issues
- Invalid mobile number formats
- Duplicate file processing
- Attribution period violations

All errors are logged to `rcs_processor.log` file.