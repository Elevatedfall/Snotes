from fastapi import FastAPI, File, UploadFile, HTTPException, Form, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import shutil
import os
import uuid
import time
import json
from datetime import datetime, timedelta
import fitz
from PIL import Image, ImageEnhance
import io
import numpy as np
from typing import Optional
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Try to import pytesseract, but don't fail if it's not available
try:
    import pytesseract
    # Set the path to the Tesseract executable
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    # Test if Tesseract is working
    try:
        pytesseract.get_tesseract_version()
        HAS_OCR = True
        print("Tesseract OCR is available and working")
    except Exception as e:
        print(f"Tesseract OCR found but not working: {str(e)}")
        HAS_OCR = False
except ImportError as e:
    print(f"Tesseract OCR import failed: {str(e)}")
    HAS_OCR = False

app = FastAPI(title="PDF Page Break Optimizer",
             description="Optimize PDF page breaks while preserving Samsung Notes styles")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Get the absolute path to the static directory
static_dir = Path(__file__).parent / "static"
templates_dir = Path(__file__).parent / "templates"

# Mount static files
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
templates = Jinja2Templates(directory=str(templates_dir))

# Constants
UPLOAD_DIR = Path("uploads")
OUTPUT_DIR = Path("outputs")
EXPIRY_TIME = 30 * 60  # 30 minutes in seconds

# Processing options
PROCESSING_OPTIONS = {
    'pageBreaks': 'pageBreaks',
    'pageBreaksOCR': 'pageBreaksOCR',
    'advanced': 'advanced',
    'ocrOnly': 'ocrOnly'
}

# Create directories if they don't exist
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

# Store file expiry times
file_expiry = {}

class PDFHandler:
    def __init__(self, input_path: str, output_path: str, dpi: int = 300, margin: int = 50,
                 min_content_threshold: float = 0.3, ocr_language: str = 'eng',
                 layout_preservation: str = 'strict'):
        self.input_path = input_path
        self.output_path = output_path
        self.dpi = dpi
        self.margin = margin
        self.min_content_threshold = min_content_threshold
        self.ocr_language = ocr_language
        self.layout_preservation = layout_preservation
        self.doc = None
        self.output_doc = None
        
        try:
            self.doc = fitz.open(input_path)
            logger.info(f"Opened PDF with {len(self.doc)} pages")
        except Exception as e:
            logger.error(f"Error opening PDF: {str(e)}")
            raise HTTPException(
                status_code=400,
                detail=f"Could not open PDF file: {str(e)}"
            )

    def cleanup(self):
        """Clean up any open file handles"""
        try:
            if self.doc:
                self.doc.close()
                self.doc = None
            if self.output_doc:
                self.output_doc.close()
                self.output_doc = None
        except Exception as e:
            logger.error(f"Error during cleanup: {str(e)}")

    def process_page_breaks(self, dpi: int = 300, margin: float = 0.05, language: str = 'eng') -> dict:
        """Process PDF with page break optimization"""
        try:            # Get first page dimensions and original DPI
            first_page = self.doc[0]
            page_width = first_page.rect.width
            page_height = first_page.rect.height
            
            # Use a significantly higher DPI for better quality
            processing_dpi = 600  # Increased from 300 to 600 for better quality
            scale = processing_dpi / 72.0  # Convert DPI to zoom factor
            
            # We'll use this zoom matrix for high-quality rendering
            zoom_matrix = fitz.Matrix(scale, scale)

            # Extract pages at high resolution
            pages = []
            total_height = 0
            page_heights = []
            
            for page_num in range(len(self.doc)):
                page = self.doc[page_num]
                # Use high-quality rendering
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                pages.append(img)
                page_heights.append(img.height)
                total_height += img.height

            # Create combined image with minimal gaps
            gap = int(page_height * scale * 0.01)  # 1% gap
            combined_height = total_height + gap * (len(pages) - 1)
            combined_image = Image.new('RGB', (pages[0].width, combined_height), 'white')
            
            # Track original page boundaries
            original_boundaries = []
            y_offset = 0
            
            for img in pages:
                combined_image.paste(img, (0, y_offset))
                original_boundaries.append(y_offset)
                y_offset += img.height + gap

            original_boundaries.append(combined_height)
            
            # Convert to grayscale for density analysis
            gray = np.array(combined_image.convert('L'))
            
            # Calculate content density with rolling window
            window_size = int(page_height * scale * 0.02)  # 2% of page height
            density = []
            
            # Find natural break points near original page boundaries
            break_points = []
            for i in range(len(original_boundaries) - 1):
                current_boundary = original_boundaries[i]
                next_boundary = original_boundaries[i + 1]
                
                # Search window around original boundary
                search_range = int(page_height * scale * 0.15)  # 15% search range
                search_start = max(current_boundary, next_boundary - search_range)
                search_end = min(combined_height, next_boundary + search_range)
                
                # Find best break point within search window
                best_break = next_boundary
                min_density = float('inf')
                
                for y in range(search_start, search_end):
                    if y >= len(gray):
                        continue
                    # Calculate density in a small window around this point
                    window_start = max(0, y - window_size // 2)
                    window_end = min(len(gray), y + window_size // 2)
                    current_density = np.mean(gray[window_start:window_end] < 240)
                    
                    if current_density < min_density:
                        # Only accept break point if it creates a reasonable page size
                        if y - (break_points[-1] if break_points else current_boundary) < page_height * scale * 1.2:
                            min_density = current_density
                            best_break = y
                
                if best_break > (break_points[-1] if break_points else 0):
                    break_points.append(best_break)
            
            # Add final break point if not already included
            if break_points[-1] < combined_height:
                break_points.append(combined_height)
            
            # Create output PDF with high quality
            self.output_doc = fitz.open()
            
            start_y = 0
            for break_y in break_points:
                if break_y <= start_y:
                    continue
                    
                new_page = self.output_doc.new_page(width=page_width, height=page_height)
                page_content = combined_image.crop((0, start_y, combined_image.width, break_y))
                
                # Calculate content placement with minimal margins
                margin_x = page_width * margin
                margin_y = page_height * margin
                content_width = page_width - 2 * margin_x
                content_height = page_height - 2 * margin_y
                
                scale_w = content_width / page_content.width
                scale_h = content_height / page_content.height
                scale = min(scale_w, scale_h)
                
                new_width = int(page_content.width * scale)
                new_height = int(page_content.height * scale)
                  # High-quality resize with improved quality preservation
                page_content = page_content.resize((new_width, new_height), Image.Resampling.LANCZOS)
                
                # Apply sharpening to maintain clarity
                enhancer = ImageEnhance.Sharpness(page_content)
                page_content = enhancer.enhance(1.2)  # Slight sharpening to counter resize blur
                
                # Center content
                x = (page_width - new_width) / 2
                y = (page_height - new_height) / 2
                
                # Convert to high-quality PNG with maximum quality settings
                img_bytes = io.BytesIO()
                page_content.save(img_bytes, format='PNG', optimize=False, quality=100)
                
                # Insert image
                rect = fitz.Rect(x, y, x + new_width, y + new_height)
                new_page.insert_image(rect, stream=img_bytes)
                
                start_y = break_y
            
            # Save with maximum quality
            self.output_doc.save(
                str(self.output_path),
                garbage=4,
                deflate=True,
                clean=True,
                linear=False,  # Changed to False to prevent issues with complex pages
                pretty=False
            )
            
            return {
                "success": True,
                "message": f"Processed {len(self.output_doc)} pages with optimized breaks (original: {len(self.doc)} pages)",
                "pages": len(self.output_doc)
            }
            
        except Exception as e:
            logger.error(f"Error in process_page_breaks: {str(e)}")
            raise HTTPException(status_code=500, detail=str(e))

    def _is_grayscale(self, img):
        """Check if image can be converted to grayscale without losing information"""
        if img.mode == 'L':
            return True
        
        # Check a sample of pixels
        pixels = img.getcolors(img.size[0] * img.size[1])
        if not pixels:
            return False
        
        # Check if R, G, B values are equal for each pixel
        return all(abs(r - g) <= 2 and abs(g - b) <= 2 
                  for count, (r, g, b) in pixels)

    def _preserve_image_quality(self, pil_image: Image.Image):
        """Converts PIL image to high-quality PNG bytes while preserving quality"""
        img_bytes = io.BytesIO()
        pil_image.save(img_bytes, format='PNG', optimize=False, quality=100)
        return img_bytes.getvalue()

    def process_ocr(self):
        """Process PDF with OCR"""
        if not HAS_OCR:
            raise HTTPException(
                status_code=400,
                detail="OCR functionality is not available. Please install Tesseract OCR first."
            )
        
        try:
            logger.info("Processing OCR")
            
            # Ensure document is open
            if not self.doc:
                self.doc = fitz.open(self.input_path)
            
            if not self.doc or len(self.doc) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or empty PDF document"
                )
            
            # Create output document
            self.output_doc = fitz.open()
            
            # Configure OCR settings
            custom_config = f'--oem 3 --psm 3 -l {self.ocr_language}'
            
            for page_num in range(len(self.doc)):
                page = self.doc[page_num]
                logger.info(f"Processing page {page_num + 1} of {len(self.doc)}")
                
                try:
                    # Get page as image with optimized settings
                    pix = page.get_pixmap(matrix=fitz.Matrix(self.dpi/72, self.dpi/72), alpha=False)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    
                    # Optimize image for OCR
                    img = img.convert('L')  # Convert to grayscale
                    img = img.point(lambda x: 0 if x < 128 else 255, '1')  # Binarize
                    
                    # Perform OCR with custom configuration
                    ocr_pdf = pytesseract.image_to_pdf_or_hocr(
                        img, 
                        extension='pdf',
                        lang=self.ocr_language,
                        config=custom_config
                    )
                    
                    # Save OCR result to temporary file
                    temp_ocr = f"temp_ocr_{page_num}.pdf"
                    with open(temp_ocr, "wb") as f:
                        f.write(ocr_pdf)
                    
                    try:
                        # Add OCR page to output document
                        ocr_doc = fitz.open(temp_ocr)
                        if ocr_doc.page_count > 0:  # Verify page was created
                            self.output_doc.insert_pdf(ocr_doc)
                        else:
                            # If OCR failed, insert original page with optimization
                            self.output_doc.insert_pdf(
                                self.doc,
                                from_page=page_num,
                                to_page=page_num
                            )
                        ocr_doc.close()
                    finally:
                        # Clean up temp file
                        if os.path.exists(temp_ocr):
                            os.remove(temp_ocr)
                    
                    logger.info(f"OCR completed for page {page_num + 1}")
                    
                except Exception as page_error:
                    logger.error(f"Error processing page {page_num + 1}: {str(page_error)}")
                    # If page processing fails, insert original page with optimization
                    self.output_doc.insert_pdf(
                        self.doc,
                        from_page=page_num,
                        to_page=page_num
                    )
            
            if self.output_doc.page_count == 0:
                raise Exception("No pages were processed successfully")
            
            # Save the output PDF with optimization
            self.output_doc.save(
                self.output_path,
                garbage=4,
                deflate=True,
                clean=True,
                pretty=False,
                linear=True
            )
            self.cleanup()
            
            return {
                'success': True,
                'message': 'OCR processing completed successfully',
                'processed_pages': len(self.doc)
            }
            
        except Exception as e:
            logger.error(f"Error in OCR processing: {str(e)}")
            self.cleanup()
            raise HTTPException(
                status_code=500,
                detail=f"Error processing OCR: {str(e)}"
            )

    def process(self, processing_type: str):
        """Main processing function"""
        try:
            result = None
            
            # Ensure document is open
            if not self.doc:
                self.doc = fitz.open(self.input_path)
            
            if not self.doc or len(self.doc) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or empty PDF document"
                )
            
            if processing_type == 'pageBreaks':
                result = self.process_page_breaks()
            elif processing_type == 'pageBreaksOCR':
                # First process page breaks
                page_break_result = self.process_page_breaks()
                if not page_break_result['success']:
                    raise Exception(page_break_result['message'])
                
                # Then process OCR
                temp_output = self.output_path.replace('.pdf', '_temp.pdf')
                shutil.move(self.output_path, temp_output)
                
                # Update paths and process OCR
                self.input_path = temp_output
                self.doc = fitz.open(self.input_path)
                result = self.process_ocr()
                
                # Clean up temp file
                if os.path.exists(temp_output):
                    os.remove(temp_output)
                
            elif processing_type == 'ocrOnly':
                result = self.process_ocr()
            else:
                raise ValueError(f"Unknown processing type: {processing_type}")
            
            return result
            
        except Exception as e:
            self.cleanup()
            raise e

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/process")
async def process_pdf(
    file: UploadFile = File(...),
    options: str = Form(...),
    dpi: Optional[int] = Form(300),
    margin: Optional[int] = Form(50),
    language: Optional[str] = Form('eng')
):
    """Process uploaded PDF file"""
    input_path = None
    output_path = None
    handler = None
    try:
        logger.info(f"Processing PDF with options: {options}")
        logger.info(f"Settings: dpi={dpi}, margin={margin}, language={language}")
        
        # Parse options
        options_list = json.loads(options)
        
        if not options_list or len(options_list) != 1:
            raise HTTPException(
                status_code=400,
                detail="Please select exactly one processing option"
            )
        
        processing_type = options_list[0]
        if processing_type not in PROCESSING_OPTIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid processing type: {processing_type}"
            )
        
        # Validate file
        if not file.filename.lower().endswith('.pdf'):
            raise HTTPException(
                status_code=400,
                detail="Only PDF files are supported"
            )
        
        # Generate unique filenames
        file_id = str(uuid.uuid4())
        input_path = UPLOAD_DIR / f"{file_id}_input.pdf"
        output_path = OUTPUT_DIR / f"{file_id}_output.pdf"
        
        logger.info(f"Saving uploaded file to: {input_path}")
        
        # Save uploaded file
        with open(input_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        logger.info("File saved successfully")
        
        # Process PDF
        handler = PDFHandler(
            str(input_path),
            str(output_path),
            dpi=dpi,
            margin=margin,
            ocr_language=language
        )
        
        logger.info(f"Starting PDF processing with type: {processing_type}")
        
        # Process based on selected option
        result = handler.process(processing_type)
        
        logger.info("PDF processing completed")
        
        # Set file expiry
        expiry_time = time.time() + EXPIRY_TIME
        file_expiry[str(output_path)] = expiry_time
        
        return {
            "success": True,
            "message": result['message'],
            "download_url": f"/download/{file_id}_output.pdf",
            "expires_in": "30 minutes"
        }
        
    except HTTPException as he:
        logger.error(f"HTTP Exception: {str(he)}")
        raise he
    except Exception as e:
        logger.error(f"Error processing PDF: {str(e)}", exc_info=True)
        # Clean up files
        if handler:
            handler.cleanup()
        if input_path and os.path.exists(input_path):
            try:
                os.remove(input_path)
            except Exception as e:
                logger.warning(f"Could not remove input file: {str(e)}")
        if output_path and os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception as e:
                logger.warning(f"Could not remove output file: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/download/{filename}")
async def download_pdf(filename: str):
    """Download processed PDF file"""
    try:
        logger.info(f"Download requested for file: {filename}")
        file_path = OUTPUT_DIR / filename
        
        # Check if file exists
        if not file_path.exists():
            logger.error(f"File not found: {file_path}")
            raise HTTPException(
                status_code=404, 
                detail="File not found. It may have expired or been already downloaded."
            )
        
        # Check if file has expired
        if str(file_path) in file_expiry:
            if time.time() > file_expiry[str(file_path)]:
                logger.info(f"File expired: {file_path}")
                # Clean up expired file
                os.remove(file_path)
                del file_expiry[str(file_path)]
                raise HTTPException(
                    status_code=404,
                    detail="File has expired. Please process your PDF again."
                )
        
        logger.info(f"Serving file: {file_path}")
        headers = {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type',
            'Content-Disposition': f'attachment; filename="{filename}"'
        }
        
        return FileResponse(
            file_path,
            media_type="application/pdf",
            filename=filename,
            headers=headers
        )
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Error serving file {filename}: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Error downloading file: {str(e)}"
        )

@app.get("/api/check-ocr")
async def check_ocr():
    """Check if OCR functionality is available"""
    try:
        if HAS_OCR:
            version = pytesseract.get_tesseract_version()
            return {
                "ocr_available": True,
                "version": str(version),
                "tesseract_cmd": pytesseract.pytesseract.tesseract_cmd
            }
        else:
            return {
                "ocr_available": False,
                "error": "Tesseract OCR is not available"
            }
    except Exception as e:
        return {
            "ocr_available": False,
            "error": str(e)
        }

@app.post("/api/terminal-command")
async def handle_terminal_command(command: str = Form(...)):
    try:
        # Handle different terminal commands
        if command.lower() == "pagebreak":
            return {"success": True, "message": "Page Break Detection selected", "action": "pageBreaks"}
        elif command.lower() == "pagebreak ocr":
            return {"success": True, "message": "Page Break + OCR selected", "action": "pageBreaksOCR"}
        elif command.lower() == "ocr":
            return {"success": True, "message": "OCR Only selected", "action": "ocrOnly"}
        else:
            return {"success": False, "message": "Unknown command. Available commands: pagebreak, pagebreak ocr, ocr"}
    except Exception as e:
        return {"success": False, "message": str(e)}

# Cleanup task for expired files
def cleanup_expired_files():
    current_time = time.time()
    expired_files = [
        file_path for file_path, expiry_time in file_expiry.items()
        if current_time > expiry_time
    ]
    
    for file_path in expired_files:
        try:
            os.remove(file_path)
            del file_expiry[file_path]
        except (FileNotFoundError, KeyError):
            pass

# Run cleanup periodically
@app.on_event("startup")
@app.on_event("shutdown")
async def cleanup():
    cleanup_expired_files()