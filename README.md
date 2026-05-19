# Tamil Nadu Electoral Roll Statistics Extraction Workflow

This directory is configured with a fully automated, high-precision OCR extraction pipeline to process electoral roll scanned image PDFs and consolidate their statistics into Excel and CSV files.

---

## Workspace Structure

- **`src/`**: Folder where you place your electoral roll PDFs (e.g., `ENG-11-WI.pdf`, `ENG-12-WI.pdf`, etc.).
- **`venv/`**: A fully configured Python virtual environment containing all required libraries.
- **`process_electoral_rolls.py`**: The dynamic extraction and consolidation automation engine.
- **`requirements.txt`**: List of all package dependencies.
- **`electoral_roll_summary.csv`**: The master CSV database containing the consolidated summary of all parts.
- **`electoral_roll_summary.xlsx`**: The master Excel database, kept in perfect sync.

---

## How to Use the Workflow

### Step 1: Add New PDFs
Whenever you receive new electoral roll PDFs, simply drop them into the `src/` directory.

### Step 2: Activate the Virtual Environment (Optional but Recommended)
Open a terminal in the `VOTERS` folder and activate the environment:
- **Command Prompt**:
  ```cmd
  venv\Scripts\activate.bat
  ```
- **PowerShell**:
  ```powershell
  .\venv\Scripts\Activate.ps1
  ```

### Step 3: Run the Processing Engine
Execute the processing script:
- **Using the virtual environment Python directly**:
  ```powershell
  .\venv\Scripts\python process_electoral_rolls.py
  ```
- **If the virtual environment is already activated**:
  ```bash
  python process_electoral_rolls.py
  ```

---

## Features and Self-Healing Capabilities

1. **Incremental Processing (No Duplicates)**:
   By default, the script reads your existing CSV and checks which Part Numbers have already been processed. It will **skip already processed PDFs** to save time and prevent duplicate rows.
   
2. **Scanned PDF Fallback Engine**:
   Scanned rolls often have unprinted cells on Page 0 (e.g. Part 12) or OCR scanning gaps (e.g. Part 19). The script automatically detects these gaps and falls back to rendering and OCR-parsing the **SUMMARY OF ELECTORS** page (second-to-last page) near the end of the roll, applying mathematical relationships ($\text{Total} \equiv \text{Male} + \text{Female} + \text{Third Gender}$) to recover missing counts.

3. **Force Overwrite / Reprocess Mode**:
   If you ever want to completely reprocess all PDFs and regenerate the entire database from scratch, run the script with the `--overwrite` flag:
   ```powershell
   .\venv\Scripts\python process_electoral_rolls.py --overwrite
   ```

4. **Excel Lock Handling**:
   The script automatically closes and releases any background file locks on `electoral_roll_summary.xlsx` held by open Excel instances before saving, preventing file access crashes.
