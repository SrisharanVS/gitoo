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

async def ocr_image_words(file_path):
    """Performs Windows OCR and returns list of words with coordinates."""
    file = await StorageFile.get_file_from_path_async(os.path.abspath(file_path))
    stream = await file.open_async(1)
    decoder = await BitmapDecoder.create_async(stream)
    software_bitmap = await decoder.get_software_bitmap_async()
    engine = OcrEngine.try_create_from_user_profile_languages()
    result = await engine.recognize_async(software_bitmap)
    words = []
    for line in result.lines:
        for word in line.words:
            rect = word.bounding_rect
            words.append({
                "text": word.text,
                "x": rect.x,
                "y": rect.y,
                "w": rect.width,
                "h": rect.height
            })
    return words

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

def parse_counts_from_page0(words):
    """Attempts to parse Male, Female, Third Gender, and Total counts from Page 0 using spatial coordinates."""
    male, female, third_gender, total = None, None, 0, None
    
    # 1. Locate the electors table header dynamically by looking for Male/Female
    y_header = None
    for w in words:
        txt = w["text"].lower()
        if txt == "male" and w["y"] > 2000 and 600 <= w["x"] <= 950:
            y_header = w["y"]
            break
        elif txt == "female" and w["y"] > 2000 and 1000 <= w["x"] <= 1400:
            y_header = w["y"]
            break
            
    if y_header is None:
        y_header = 2827  # Fallback to standard coordinates
        
    # 2. Extract numeric words located directly below the header row
    row_numbers = []
    for w in words:
        if y_header + 40 < w["y"] < y_header + 160:
            clean_txt = re.sub(r'[^\d]', '', w["text"])
            if clean_txt:
                row_numbers.append({
                    "val": int(clean_txt),
                    "x": w["x"] + w["w"]/2
                })
                
    # 3. Map numeric values to their columns by horizontal X position
    for num in row_numbers:
        x = num["x"]
        val = num["val"]
        if 600 <= x <= 950:
            male = val
        elif 1000 <= x <= 1400:
            female = val
        elif 1500 <= x <= 1850:
            third_gender = val
        elif 2000 <= x <= 2350:
            total = val
            
    # 4. Resolve missing values mathematically if exactly three are present
    knowns = [male, female, third_gender, total]
    none_count = knowns.count(None)
    
    if none_count == 1:
        if total is None:
            total = male + female + third_gender
        elif male is None:
            male = max(0, total - female - third_gender)
        elif female is None:
            female = max(0, total - male - third_gender)
        elif third_gender is None:
            third_gender = max(0, total - male - female)
            
    return male, female, third_gender, total

def parse_counts_from_summary(words):
    """Parses Male, Female, Third Gender, and Total counts from Summary page using spatial coordinates & math solver."""
    # 1. Filter numeric words that belong to the table.
    table_numbers = []
    for w in words:
        if 600 < w["y"] < 3000:
            clean_txt = re.sub(r'[^\d]', '', w["text"])
            if clean_txt:
                table_numbers.append({
                    "val": int(clean_txt),
                    "x": w["x"] + w["w"]/2,
                    "y": w["y"]
                })
                
    if not table_numbers:
        return None, None, 0, None
        
    # 2. Cluster X coordinates of all numbers to find the columns.
    x_coords = [n["x"] for n in table_numbers]
    clusters = []
    for x in sorted(x_coords):
        added = False
        for c in clusters:
            avg_c = sum(c) / len(c)
            if abs(x - avg_c) < 60:
                c.append(x)
                added = True
                break
        if not added:
            clusters.append([x])
            
    cluster_centers = sorted([sum(c)/len(c) for c in clusters])
    table_col_centers = [center for center in cluster_centers if center > 1500]
    
    # Map column centers or use default expected layout coordinates
    cols = {
        "Male": 1710.5,
        "Female": 1915.5,
        "Third Gender": 2120.0,
        "Total": 2300.0
    }
    
    if len(table_col_centers) == 4:
        cols["Male"] = table_col_centers[0]
        cols["Female"] = table_col_centers[1]
        cols["Third Gender"] = table_col_centers[2]
        cols["Total"] = table_col_centers[3]
    elif len(table_col_centers) == 3:
        for c in table_col_centers:
            if abs(c - 1710) < 80:
                cols["Male"] = c
            elif abs(c - 1915) < 80:
                cols["Female"] = c
            elif abs(c - 2120) < 80:
                cols["Third Gender"] = c
            elif abs(c - 2300) < 80:
                cols["Total"] = c
                
    # 3. Group numbers into rows based on Y coordinates
    rows_grouped = []
    for tn in table_numbers:
        added = False
        for r in rows_grouped:
            avg_y = sum([item["y"] for item in r]) / len(r)
            if abs(tn["y"] - avg_y) < 25:
                r.append(tn)
                added = True
                break
        if not added:
            rows_grouped.append([tn])
            
    # Sort rows by Y
    table_rows = []
    for r in sorted(rows_grouped, key=lambda row: sum([item["y"] for item in row])/len(row)):
        row_data = {col: None for col in ["Male", "Female", "Third Gender", "Total"]}
        row_y = sum([item["y"] for item in r])/len(r)
        
        for item in r:
            closest_col = min(cols.keys(), key=lambda col: abs(item["x"] - cols[col]))
            if abs(item["x"] - cols[closest_col]) < 100:
                row_data[closest_col] = item["val"]
                
        if any(v is not None for v in row_data.values()):
            row_data["y"] = row_y
            table_rows.append(row_data)
            
    # 4. Find the key rows: Mother Roll (~736), Total Additions (~2035), Total Deletions (~2511), Net (~2760)
    grid = {
        "mother": {"Male": None, "Female": None, "Third Gender": None, "Total": None},
        "additions": {"Male": None, "Female": None, "Third Gender": None, "Total": None},
        "deletions": {"Male": None, "Female": None, "Third Gender": None, "Total": None},
        "net": {"Male": None, "Female": None, "Third Gender": None, "Total": None}
    }
    
    def find_closest(target_y):
        candidates = [r for r in table_rows if abs(r["y"] - target_y) < 100]
        if candidates:
            return min(candidates, key=lambda r: abs(r["y"] - target_y))
        return None
        
    r_mother = find_closest(736)
    r_additions = find_closest(2035)
    r_deletions = find_closest(2511)
    r_net = find_closest(2760)
    
    if r_mother:
        for c in grid["mother"]: grid["mother"][c] = r_mother[c]
    if r_additions:
        for c in grid["additions"]: grid["additions"][c] = r_additions[c]
    if r_deletions:
        for c in grid["deletions"]: grid["deletions"][c] = r_deletions[c]
    if r_net:
        for c in grid["net"]: grid["net"][c] = r_net[c]
        
    # 5. Sanitize the grid: if Total < Male or Total < Female, it is an OCR error, clear Total
    col_names = ["Male", "Female", "Third Gender", "Total"]
    row_names = ["mother", "additions", "deletions", "net"]
    
    for r_name in row_names:
        r = grid[r_name]
        # Default Third Gender to 0 if not detected
        if r["Third Gender"] is None:
            r["Third Gender"] = 0
            
        if r["Total"] is not None:
            if r["Male"] is not None and r["Total"] < r["Male"]:
                r["Total"] = None
            elif r["Female"] is not None and r["Total"] < r["Female"]:
                r["Total"] = None
                
    # 6. Iterative Grid Constraint Solver
    changed = True
    iterations = 0
    while changed and iterations < 10:
        changed = False
        iterations += 1
        
        # Horizontal solving: Total = Male + Female + Third Gender
        for r_name in row_names:
            r = grid[r_name]
            known_cols = [c for c in ["Male", "Female", "Third Gender", "Total"] if r[c] is not None]
            if len(known_cols) == 3:
                if r["Total"] is None:
                    r["Total"] = r["Male"] + r["Female"] + r["Third Gender"]
                    changed = True
                else:
                    missing_col = [c for c in ["Male", "Female", "Third Gender"] if r[c] is None][0]
                    other_sum = sum(r[c] for c in ["Male", "Female", "Third Gender"] if r[c] is not None)
                    r[missing_col] = max(0, r["Total"] - other_sum)
                    changed = True
                    
        # Vertical solving: Net = Mother + Additions - Deletions
        for c in col_names:
            known_rows = [r_name for r_name in row_names if grid[r_name][c] is not None]
            if len(known_rows) == 3:
                if grid["net"][c] is None:
                    grid["net"][c] = max(0, grid["mother"][c] + grid["additions"][c] - grid["deletions"][c])
                    changed = True
                elif grid["mother"][c] is None:
                    grid["mother"][c] = max(0, grid["net"][c] - grid["additions"][c] + grid["deletions"][c])
                    changed = True
                elif grid["additions"][c] is None:
                    grid["additions"][c] = max(0, grid["net"][c] - grid["mother"][c] + grid["deletions"][c])
                    changed = True
                elif grid["deletions"][c] is None:
                    grid["deletions"][c] = max(0, grid["mother"][c] + grid["additions"][c] - grid["net"][c])
                    changed = True
                    
    # Return solved Net Electors row values
    male = grid["net"]["Male"]
    female = grid["net"]["Female"]
    third_gender = grid["net"]["Third Gender"]
    total = grid["net"]["Total"]
    
    return male, female, third_gender, total

async def process_pdf(pdf_path, loop):
    filename = os.path.basename(pdf_path)
    print(f"\nProcessing {filename}...")
    doc = fitz.open(pdf_path)
    
    # 1. OCR Page 0 to get Part No, Booth Name, and elector counts
    page_0 = doc[0]
    pix_0 = page_0.get_pixmap(dpi=300)
    img0_path = f"temp_p0_{filename}.png"
    pix_0.save(img0_path)
    
    lines_0 = await ocr_image(img0_path)
    words_0 = await ocr_image_words(img0_path)
    if os.path.exists(img0_path):
        os.remove(img0_path)
        
    part_no, booth_name = extract_part_and_booth(lines_0, filename)
    print(f"  -> Part Number: {part_no}")
    print(f"  -> Booth Name: {booth_name}")
    
    # 2. Parse counts from Page 0 using spatial coordinates
    male, female, third_gender, total = parse_counts_from_page0(words_0)
    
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
        
        words_sum = await ocr_image_words(img_sum_path)
        if os.path.exists(img_sum_path):
            os.remove(img_sum_path)
            
        s_male, s_female, s_third_gender, s_total = parse_counts_from_summary(words_sum)
        
        # Update values if successfully retrieved
        if s_male is not None: male = s_male
        if s_female is not None: female = s_female
        if s_third_gender is not None: third_gender = s_third_gender
        if s_total is not None: total = s_total
        
        # Mathematical deduction & validation check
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
