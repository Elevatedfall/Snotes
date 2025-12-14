# PDF Processor Documentation

## Overview
This application provides PDF processing capabilities with two main features:
1. Intelligent page break optimization
2. OCR (Optical Character Recognition)

These features can be used independently or together. The code is designed to maintain separation of concerns while allowing for flexible combination of features.

## Core Components

### PDFProcessor Class
The main class that handles all PDF processing operations. Located in `app/core/pdf_processor.py`.

```python
class PDFProcessor:
    def __init__(self, dpi: int = 300, margin: int = 50, min_content_threshold: float = 0.3):
```
- `dpi`: Resolution for image processing (default: 300)
- `margin`: Margin around content (default: 50 pixels)
- `min_content_threshold`: Threshold for content detection (default: 0.3)

## Page Break Algorithm

### 1. Content Density Analysis
```python
def _analyze_content_density(self, image: np.ndarray, window_size: int = 100) -> np.ndarray:
```
- Converts image to grayscale if needed
- Uses a rolling window approach to analyze content density
- Returns a 1D array representing content density per row
- More sensitive threshold (240) for better text detection

### 2. Break Point Detection
```python
def _find_break_points(self, density: np.ndarray, target_height_px: int) -> list:
```
- Finds optimal points to break the document
- Uses content density to identify natural breaks
- Allows for flexible page heights (80% to 120% of target)
- Falls back to target height if no good break point found

### 3. Page Size Normalization
```python
def _normalize_page_sizes(self, pages: list, target_height: int) -> list:
```
- Maintains content integrity
- Preserves exact content positioning
- Adds padding only where needed
- Distributes padding intelligently (1/3 at top)

## OCR Implementation

### 1. Single Image OCR
```python
def _apply_ocr_to_image(self, image: Image.Image) -> str:
```
- Converts image to RGB if needed
- Uses Tesseract OCR
- Returns extracted text as string
- Handles errors gracefully

### 2. Full PDF OCR
```python
def _apply_ocr_to_pdf(self, pdf_path: str) -> Dict[int, str]:
```
- Processes all pages in PDF
- Returns dictionary mapping page numbers to text
- Uses high DPI for better OCR accuracy
- Handles document closure properly

## Main Processing Pipeline

### 1. Page Break Processing
```python
def process_pdf(self, input_path: str, output_path: str, apply_ocr: bool = False) -> Dict:
```
1. Opens input PDF
2. Extracts pages as images
3. Combines into single long image
4. Analyzes content density
5. Finds break points
6. Creates normalized pages
7. Optionally applies OCR
8. Saves processed PDF
9. Generates markdown with OCR text if applicable

### 2. Standalone OCR
```python
def apply_ocr_only(self, input_path: str) -> Dict:
```
- Applies OCR without page break processing
- Creates markdown file with extracted text
- Returns success status and page count

## Error Handling
- Proper document closure in finally blocks
- Detailed error messages
- Graceful fallbacks
- Status reporting through return dictionaries

## Output Formats
1. Processed PDF file
2. Markdown file with OCR text (when OCR is applied)
3. Status dictionary containing:
   - Success/failure status
   - Message
   - Page counts
   - OCR status

## Usage Examples

### Page Break Processing Only
```python
processor = PDFProcessor()
result = processor.process_pdf("input.pdf", "output.pdf")
```

### OCR Only
```python
processor = PDFProcessor()
result = processor.apply_ocr_only("input.pdf")
```

### Combined Processing
```python
processor = PDFProcessor()
result = processor.process_pdf("input.pdf", "output.pdf", apply_ocr=True)
```

## Return Values
All methods return a dictionary containing:
```python
{
    'success': bool,          # Operation success status
    'message': str,           # Status message or error description
    'original_pages': int,    # Number of pages in input
    'processed_pages': int,   # Number of pages in output
    'ocr_applied': bool,      # Whether OCR was applied
    'ocr_pages': int         # Number of pages with extracted text
}
``` 