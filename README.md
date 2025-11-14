# RCS File Processor

A comprehensive solution for processing RCS files with PostgreSQL database integration, automatic data cleanup, and attribution period management.

## 🚀 Quick Start

1. **Install dependencies:**
```powershell
cd d:\RCS
python setup.py
```

2. **Process RCS files:**
```powershell
python rcs_utility.py --file your_rcs_file.csv
```

## ✨ New Features

### 🧹 **Automatic Data Cleanup**
- Automatically removes data older than 16 days
- Prevents database bloat
- Runs before each file processing
- Can be disabled if needed

### 📤 **Export Eligible Numbers**
After processing, you get:
- List of eligible mobile numbers in the result
- Export to CSV file functionality
- Real-time eligible numbers query

### 📊 **Enhanced Processing Results**
```python
result = processor.process_rcs_file("file.csv")
print(result)
# Output:
{
    'status': 'success',
    'eligible_for_rcs': 150,
    'eligible_mobile_numbers': ['1234567890', '9876543210', ...],
    'cleanup_results': {
        'rcs_data_removed': 50,
        'history_removed': 45
    }
}
```

## 🛠️ Usage Methods

### Method 1: Interactive Utility (Recommended)
```powershell
python rcs_utility.py
```
Choose from menu:
1. Full workflow (cleanup + process + export)
2. Cleanup old data only  
3. Export eligible numbers only

### Method 2: Command Line
```powershell
# Full workflow with file
python rcs_utility.py --file your_file.csv

# Just cleanup old data
python rcs_utility.py --cleanup-only

# Just export eligible numbers
python rcs_utility.py --export-only
```

### Method 3: Python Script
```python
from rcs_processor import RCSProcessor

processor = RCSProcessor(database_config)

# Process with automatic cleanup
result = processor.process_rcs_file("file.csv")

# Get eligible numbers for your campaigns
eligible_numbers = result['eligible_mobile_numbers']

# Or query current eligible numbers anytime
current_eligible = processor.get_eligible_mobile_numbers()

# Export to file
processor.export_eligible_numbers_to_file("eligible_numbers.csv")
```

## 🔄 Complete Workflow

When you run the processor, here's what happens:

1. **🧹 Cleanup Phase**
   - Removes records older than 16 days
   - Keeps database lean and fast

2. **📁 Processing Phase**
   - Extracts mobile numbers from your file
   - Checks 15-day attribution period for each number
   - Saves eligible numbers to database

3. **📤 Export Phase**
   - Provides list of eligible mobile numbers
   - Exports to timestamped CSV file
   - Ready for your RCS campaign!

## 📈 What You Get

After processing, you receive:
- **Eligible mobile numbers**: Ready for RCS campaigns
- **Processing statistics**: Counts and summaries
- **CSV export file**: `eligible_numbers_YYYYMMDD_HHMMSS.csv`
- **Cleanup report**: How much old data was removed

## 🎯 Key Benefits

✅ **Clean Database**: Automatic cleanup prevents bloat  
✅ **Fresh Data**: Only get numbers that can receive RCS  
✅ **No Duplicates**: 15-day attribution period enforcement  
✅ **Easy Export**: Get eligible numbers in CSV format  
✅ **Fast Processing**: Optimized queries and indexing  
✅ **Complete Logging**: Track all processing activities  

## 📁 Files

- `rcs_processor.py` - Main processor class
- `rcs_utility.py` - Easy-to-use utility script ⭐ **Start here**
- `example_usage.py` - Interactive examples
- `config.py` - Configuration settings
- `setup.py` - Installation script
- `database_schema.md` - Complete documentation

## 🔧 Configuration

Edit `config.py` to customize:
- Attribution period (default: 16 days)
- Cooldown period (default: 15 days)
- Mobile number patterns
- Database settings

## 📞 Example Output

```
🧹 Step 1: Cleaning up old data...
   ✓ Removed 45 old RCS records
   ✓ Removed 38 old history records

📁 Step 2: Processing new file: rcs_data.csv
   ✓ Processed 1000 records
   ✓ 720 eligible for RCS
   ✓ 280 filtered by attribution period

📤 Step 3: Exporting eligible mobile numbers...
   ✓ Exported 720 numbers to eligible_numbers_20251028_143052.csv
   📍 File location: eligible_numbers_20251028_143052.csv

📊 Final Statistics:
   • Total records in DB: 1500
   • Currently eligible for RCS: 720
   • Filtered by attribution: 780
```

---
**Ready to process your RCS files with automatic cleanup and get fresh, eligible mobile numbers? Start with `python rcs_utility.py`! 🚀**