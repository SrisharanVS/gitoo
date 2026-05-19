import asyncio
import os
import glob
import re
import argparse
import fitz
import pandas as pd
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.graphics.imaging import BitmapDecoder
from winrt.windows.storage import StorageFile

async def ocr_image(file_path):
    """Performs Windows OCR on a given image file and returns list of text lines."""
    file = await StorageFile.get_file_from_path_async(os.path.abspath(file_path))
    stream = await file.open_async(1)
    decoder = await BitmapDecoder.create_async(stream)
    software_bitmap = await decoder.get_software_bitmap_async()
    engine = OcrEngine.try_create_from_user_profile_languages()
    result = await engine.recognize_async(software_bitmap)
    return [line.text for line in result.lines]

def clean_booth_name(booth_lines):
    """Cleans and joins booth name lines."""
    text = ' '.join(booth_lines).strip()
    text = re.sub(r'^[:\-\s]+', '', text)
    text = re.sub(r'[:\-\s]+$', '', text)
    return text.strip()

def extract_part_and_booth(lines, filename):
    """Extracts the Part Number and Booth Name from Page 0 OCR lines."""
    part_no = None
    # Try filename first (extracts part number from format ENG-XX-WI.pdf)
    m_fn = re.search(r'-ENG-(\d+)-WI', filename)
    if m_fn:
        part_no = int(m_fn.group(1))
    
    # Try Page 0 OCR lines
    for line in lines[:15]:
        m_ocr = re.search(r'Part\s+N[Oo]\.?:?\s*(\d+)', line, re.IGNORECASE)
        if m_ocr:
            part_no = int(m_ocr.group(1))
            break
            
    booth_name = None
    start_booth = -1
    end_booth = -1
    for idx, line in enumerate(lines):
        line_lower = line.lower()
        if 'no. and name of polling station' in line_lower or 'name of polling station' in line_lower:
            start_booth = idx + 1
        elif 'address of polling station' in line_lower or 'address of polling' in line_lower:
            end_booth = idx
            break
            
    if start_booth != -1 and end_booth != -1:
        booth_name = clean_booth_name(lines[start_booth:end_booth])
    elif start_booth != -1:
        booth_name = clean_booth_name(lines[start_booth:start_booth+2])
        
    return part_no, booth_name

def parse_counts_from_page0(lines):
    """Attempts to parse Male, Female, Third Gender, and Total counts from Page 0 OCR lines."""
    male, female, third_gender, total = None, None, 0, None
    
    for idx, line in enumerate(lines):
        line_clean = line.strip().lower()
        if line_clean == 'male':
            if idx + 1 < len(lines):
                num_match = re.search(r'\d+', lines[idx+1])
                if num_match:
                    male = int(num_match.group())
        elif line_clean == 'female':
            if idx + 1 < len(lines):
                num_match = re.search(r'\d+', lines[idx+1])
                if num_match:
                    female = int(num_match.group())
        elif 'third gender' in line_clean:
            if idx + 1 < len(lines):
                num_match = re.search(r'\d+', lines[idx+1])
                if num_match and lines[idx+1].strip().isdigit():
                    third_gender = int(num_match.group())
        elif line_clean == 'total':
            if idx + 1 < len(lines):
                num_match = re.search(r'\d+', lines[idx+1])
                if num_match:
                    total = int(num_match.group())
                    
    # Double-check for merged lines like "Male 443" or "Total 883"
    for line in lines:
        line_lower = line.lower()
        if 'male' in line_lower and male is None:
            m = re.search(r'male\s+(\d+)', line_lower)
            if m:
                male = int(m.group(1))
        if 'female' in line_lower and female is None:
            m = re.search(r'female\s+(\d+)', line_lower)
            if m:
                female = int(m.group(1))
        if 'total' in line_lower and total is None:
            m = re.search(r'total\s+(\d+)', line_lower)
            if m:
                total = int(m.group(1))
                
    return male, female, third_gender, total

def parse_counts_from_summary(lines):
    """Parses Male, Female, Third Gender, and Total counts from Summary page OCR lines."""
    male, female, third_gender, total = None, None, 0, None
    
    male_nums = []
    female_nums = []
    total_nums = []
    state = 'none'
    
    for idx, line in enumerate(lines):
        line_clean = line.strip().lower()
        
        # Stop collecting Total numbers once we reach Net Elector or B) NUMBER of modifications
        if 'net elector' in line_clean or 'number of modifications' in line_clean:
            state = 'none'
            continue
            
        # State transitions
        if line_clean == 'male':
            state = 'male'
            continue
        elif 'female' in line_clean and not any(k in line_clean for k in ['difference', 'modification']):
            state = 'female'
            continue
        elif line_clean in ['gender', 'third gender']:
            state = 'gender'
            continue
        elif line_clean == 'total':
            state = 'total'
            continue
            
        nums = [int(n) for n in re.findall(r'\b\d+\b', line_clean)]
        if nums:
            if state == 'male':
                male_nums.extend(nums)
            elif state == 'female':
                female_nums.extend(nums)
            elif state == 'total':
                total_nums.extend(nums)
                
    if male_nums:
        male = male_nums[-1]
    if female_nums:
        female = female_nums[-1]
    if total_nums:
        total = total_nums[-1]
        
    return male, female, third_gender, total

async def process_pdf(pdf_path, loop):
    filename = os.path.basename(pdf_path)
    print(f"\nProcessing {filename}...")
    doc = fitz.open(pdf_path)
    
    # 1. OCR Page 0 to get Part No and Booth Name
    page_0 = doc[0]
    pix_0 = page_0.get_pixmap(dpi=300)
    img0_path = f"temp_p0_{filename}.png"
    pix_0.save(img0_path)
    
    lines_0 = await ocr_image(img0_path)
    if os.path.exists(img0_path):
        os.remove(img0_path)
        
    part_no, booth_name = extract_part_and_booth(lines_0, filename)
    print(f"  -> Part Number: {part_no}")
    print(f"  -> Booth Name: {booth_name}")
    
    # 2. Parse counts from Page 0
    male, female, third_gender, total = parse_counts_from_page0(lines_0)
    
    # Page 0 mathematical validation
    val_passed = (male is not None) and (female is not None) and (total is not None) and (male + female + third_gender == total)
    
    if not val_passed or total < 100: # Elector counts are always > 100, smaller number is usually a page count error
        print(f"  [Warning] First-page validation failed (M={male}, F={female}, T={third_gender}, Tot={total}). Falling back to Summary page.")
        
        # OCR Summary page (second to last page of the PDF)
        summary_idx = len(doc) - 2
        page_sum = doc[summary_idx]
        pix_sum = page_sum.get_pixmap(dpi=300)
        img_sum_path = f"temp_sum_{filename}.png"
        pix_sum.save(img_sum_path)
        
        lines_sum = await ocr_image(img_sum_path)
        if os.path.exists(img_sum_path):
            os.remove(img_sum_path)
            
        s_male, s_female, s_third_gender, s_total = parse_counts_from_summary(lines_sum)
        
        # Update values if successfully retrieved
        if s_male is not None: male = s_male
        if s_female is not None: female = s_female
        if s_third_gender is not None: third_gender = s_third_gender
        if s_total is not None: total = s_total
        
        # Mathematical deduction & correction
        # If Total is a page count (e.g. 32/35) or missing, calculate it mathematically from Male and Female
        if male is not None and female is not None:
            expected_total = male + female + third_gender
            if total is None or total != expected_total:
                total = expected_total
        elif male is not None and total is not None and female is None:
            female = total - male - third_gender
        elif female is not None and total is not None and male is None:
            male = total - female - third_gender
            
        val_passed = (male is not None) and (female is not None) and (total is not None) and (male + female + third_gender == total)
        if val_passed:
            print(f"  [Success] Summary-page fallback successful (M={male}, F={female}, T={third_gender}, Tot={total}).")
        else:
            print(f"  [Error] Failed to resolve mathematically consistent counts (M={male}, F={female}, T={third_gender}, Tot={total}).")
    else:
        print(f"  [Success] Page 0 extraction successful (M={male}, F={female}, T={third_gender}, Tot={total}).")
        
    return {
        "Part No": part_no,
        "Booth Name": booth_name,
        "Total": total,
        "Male": male,
        "Female": female,
        "Third Gender": third_gender,
        "Filename": filename
    }

async def main():
    parser = argparse.ArgumentParser(description="Electoral Roll PDF statistics extraction pipeline.")
    parser.add_argument("--overwrite", action="store_true", help="Reprocess all PDFs and overwrite existing CSV/Excel records.")
    args = parser.parse_args()
    
    pdf_files = sorted(glob.glob('src/*.pdf'))
    if not pdf_files:
        print("No PDF files found in 'src/' directory! Please drop PDFs into 'src/' first.")
        return
        
    csv_path = "electoral_roll_summary.csv"
    xlsx_path = "electoral_roll_summary.xlsx"
    
    existing_df = None
    processed_parts = set()
    next_sno = 1
    
    if os.path.exists(csv_path) and not args.overwrite:
        print(f"Reading existing summary CSV: {csv_path}")
        existing_df = pd.read_csv(csv_path)
        processed_parts = set(existing_df["Part No"].astype(str).tolist())
        next_sno = len(existing_df) + 1
        print(f"Already processed Part numbers: {sorted(list(processed_parts))}")
        
    loop = asyncio.get_event_loop()
    new_rows = []
    
    for pdf_path in pdf_files:
        filename = os.path.basename(pdf_path)
        
        # Fast filename part check to avoid OCR if already processed
        m_fn = re.search(r'-ENG-(\d+)-WI', filename)
        if m_fn and not args.overwrite:
            fn_part = m_fn.group(1)
            if fn_part in processed_parts:
                print(f"Part {fn_part} (from filename) already exists in summary, skipping.")
                continue
                
        # Run full extraction pipeline
        res = await process_pdf(pdf_path, loop)
        part_str = str(res["Part No"])
        
        if part_str in processed_parts and not args.overwrite:
            print(f"  -> Part {part_str} already exists in CSV, skipping duplicate row.")
            continue
            
        new_row = {
            "S.No": next_sno,
            "Part No": res["Part No"],
            "Booth Name": res["Booth Name"],
            "Total": res["Total"],
            "Male": res["Male"],
            "Female": res["Female"],
            "Third Gender": res["Third Gender"]
        }
        new_rows.append(new_row)
        next_sno += 1
        
    if new_rows:
        new_df = pd.DataFrame(new_rows)
        # Order columns as expected
        new_df = new_df[["S.No", "Part No", "Booth Name", "Total", "Male", "Female", "Third Gender"]]
        
        if existing_df is not None and not args.overwrite:
            consolidated_df = pd.concat([existing_df, new_df], ignore_index=True)
        else:
            # Overwrite mode or creating new file
            consolidated_df = new_df
            
        # Kill Excel to unlock files defensively
        os.system("taskkill /f /im excel.exe 2>nul")
        
        consolidated_df.to_csv(csv_path, index=False)
        consolidated_df.to_excel(xlsx_path, index=False)
        print(f"\n[Success] Appended {len(new_rows)} new parts to {csv_path} and {xlsx_path}.")
    else:
        print("\nNo new PDFs to process. All files in 'src/' have already been summarized.")
        if existing_df is not None:
            consolidated_df = existing_df
        else:
            consolidated_df = pd.DataFrame()
            
    if not consolidated_df.empty:
        print("\n=== CURRENT CONSOLIDATED ELECTOR SUMMARY ===")
        print(consolidated_df.to_markdown(index=False))

if __name__ == '__main__':
    asyncio.run(main())
