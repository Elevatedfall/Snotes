import fitz  # PyMuPDF
from PIL import Image
import io
import numpy as np
from typing import Dict, Optional
import logging
import pytesseract
import os
from pathlib import Path

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PDFProcessor:
    def __init__(self, dpi: int = 300, margin: int = 50, min_content_threshold: float = 0.3):
        self.dpi = dpi
        self.margin = margin
        self.min_content_threshold = min_content_threshold
        self.doc = None
        self.output_doc = None
        logger.info(f"Initialized PDFProcessor with DPI={dpi}, margin={margin}")
        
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

    def _analyze_content_density(self, image: np.ndarray, window_size: int = 100) -> np.ndarray:
        """Analyze content density using rolling window - optimized version"""
        # Convert to grayscale if needed
        if len(image.shape) == 3:
            gray = np.mean(image, axis=2)
        else:
            gray = image
            
        # Optimize: Use vectorized operations for better performance
        kernel = np.ones(window_size) / window_size
        # Calculate density using convolution
        rows = np.mean(gray < 240, axis=1)  # Get row-wise density
        density = np.convolve(rows, kernel, mode='same')
        
        return density
    
    def _find_break_points(self, density: np.ndarray, target_height_px: int) -> list:
        """Find optimal page break points - optimized version"""
        breaks = []
        current_pos = 0
        min_height = int(target_height_px * 0.8)  # Allow some variation
        max_height = int(target_height_px * 1.2)
        
        while current_pos < len(density):
            # Define search window
            min_pos = int(current_pos + min_height)
            max_pos = int(min(len(density), current_pos + max_height))
            
            if max_pos - current_pos < min_height:
                break
            
            # Find best break point in window
            window = density[min_pos:max_pos]
            if len(window) == 0:
                break
            
            # Optimize: Use numpy operations for finding local minima
            # Pad the window to handle edge cases
            padded = np.pad(window, (1, 1), mode='edge')
            # Find local minima using vectorized operations
            is_min = (padded[1:-1] < padded[:-2]) & (padded[1:-1] < padded[2:])
            is_low = padded[1:-1] < self.min_content_threshold
            minima_mask = is_min & is_low
            minima_indices = np.where(minima_mask)[0]
            
            if len(minima_indices) > 0:
                # Choose the deepest minimum
                best_idx = minima_indices[np.argmin(window[minima_indices])]
                break_point = int(min_pos + best_idx)
                breaks.append(break_point)
                current_pos = break_point
            else:
                # If no good break point, use target height
                force_break = int(min_pos + (max_pos - min_pos) // 2)
                breaks.append(force_break)
                current_pos = force_break
        
        return breaks

    def _normalize_page_sizes(self, pages: list, target_height: int) -> list:
        """Normalize page sizes while preserving content integrity"""
        normalized = []
        
        for page in pages:
            if page.height >= target_height:
                # If page is already taller than target, keep it as is
                normalized.append(page)
                continue
            
            # Calculate required padding
            padding_needed = target_height - page.height
            
            # Create new page with padding
            new_page = Image.new("RGB", (page.width, target_height), (255, 255, 255))
            
            # Calculate padding distribution
            top_padding = padding_needed // 3  # Less padding at top
            
            # Paste original content
            new_page.paste(page, (0, top_padding))
            normalized.append(new_page)
        
        return normalized

    def _apply_ocr_to_image(self, image: Image.Image) -> str:
        """Apply OCR to a single image and return the extracted text"""
        try:
            # Convert image to RGB if needed
            if image.mode != 'RGB':
                image = image.convert('RGB')
            
            # Extract text using Tesseract
            text = pytesseract.image_to_string(image)
            return text.strip()
        except Exception as e:
            logger.error(f"Error in OCR processing: {str(e)}")
            return ""

    def _apply_ocr_to_pdf(self, pdf_path: str) -> Dict[int, str]:
        """Apply OCR to all pages in a PDF and return a dictionary of page texts"""
        try:
            doc = fitz.open(pdf_path)
            page_texts = {}
            
            for page_num in range(len(doc)):
                # Get page and convert to image
                page = doc[page_num]
                pix = page.get_pixmap(matrix=fitz.Matrix(self.dpi/72, self.dpi/72))
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                
                # Apply OCR
                text = self._apply_ocr_to_image(img)
                if text:
                    page_texts[page_num + 1] = text
                
            doc.close()
            return page_texts
            
        except Exception as e:
            logger.error(f"Error in PDF OCR processing: {str(e)}")
            return {}

    def _process_page_breaks(self, input_path: str, output_path: str) -> Dict:
        """Internal method to handle page break processing"""
        try:
            # Open the input PDF
            self.doc = fitz.open(input_path)
            total_pages = len(self.doc)
            logger.info(f"Processing PDF with {total_pages} pages...")
            
            # Get dimensions and set up scaling
            first_page = self.doc[0]
            page_width = first_page.rect.width
            page_height = first_page.rect.height
            scale = self.dpi / 72
            
            scaled_width = int(page_width * scale)
            scaled_height = int(page_height * scale)
            
            # Extract and combine pages
            logger.info("Extracting pages...")
            page_images = []
            total_height = 0
            
            for page_num in range(total_pages):
                page = self.doc.load_page(page_num)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                page_images.append(img)
                total_height += img.height
            
            # Create combined image
            logger.info("Creating combined image...")
            long_image = Image.new("RGB", (scaled_width, total_height), (255, 255, 255))
            y_position = 0
            for img in page_images:
                long_image.paste(img, (0, y_position))
                y_position += img.height
            
            # Close input document as we have all images
            self.doc.close()
            self.doc = None
            
            # Analyze content density
            density = self._analyze_content_density(np.array(long_image))
            
            # Find break points using the optimized logic
            breaks = self._find_break_points(density, scaled_height)
            logger.info(f"Found {len(breaks)} break points")
            
            # Extract pages using the good break points
            pages = []
            start_y = 0
            
            for break_point in breaks:
                page_img = long_image.crop((0, start_y, scaled_width, break_point))
                pages.append(page_img)
                start_y = break_point
            
            # Add final page if needed
            if start_y < total_height:
                pages.append(long_image.crop((0, start_y, scaled_width, total_height)))
            
            # Calculate optimal target height (75th percentile of page heights)
            page_heights = [p.height for p in pages]
            target_height = int(np.percentile(page_heights, 75))
            logger.info(f"Normalizing page sizes to target height: {target_height}")
            
            # Normalize page sizes while preserving content
            normalized_pages = self._normalize_page_sizes(pages, target_height)
            
            # Create output PDF
            logger.info(f"Creating PDF with {len(normalized_pages)} normalized pages...")
            self.output_doc = fitz.open()
            
            # Save all pages
            for page_img in normalized_pages:
                # Convert PIL image to PNG bytes
                img_bytes = io.BytesIO()
                page_img.save(img_bytes, format="PNG", optimize=True)
                img_bytes.seek(0)
                
                # Calculate page dimensions preserving aspect ratio
                aspect_ratio = page_img.height / page_img.width
                new_width = page_width
                new_height = page_width * aspect_ratio
                
                # Create new page and insert image
                new_page = self.output_doc.new_page(width=new_width, height=new_height)
                new_page.insert_image(new_page.rect, stream=img_bytes.getvalue())
            
            # Save the page-broken PDF
            self.output_doc.save(output_path)
            self.output_doc.close()
            self.output_doc = None
            
            return {
                'success': True,
                'message': 'Page break processing completed successfully',
                'original_pages': total_pages,
                'processed_pages': len(normalized_pages)
            }
            
        except Exception as e:
            logger.error(f"Error in page break processing: {str(e)}")
            return {
                'success': False,
                'message': str(e),
                'original_pages': total_pages if 'total_pages' in locals() else 0,
                'processed_pages': 0
            }
        finally:
            self.cleanup()

    def process_pdf(self, input_path: str, output_path: str, apply_ocr: bool = False) -> Dict:
        """Process PDF with optimized page breaks and optional OCR"""
        try:
            # First apply page breaks
            logger.info("Starting page break processing...")
            page_break_result = self._process_page_breaks(input_path, output_path)
            
            if not page_break_result['success']:
                return page_break_result
            
            # If OCR is requested, process the page-broken PDF
            ocr_texts = {}
            if apply_ocr:
                logger.info("Applying OCR to processed PDF...")
                # Create a temporary file for the final output
                temp_output = str(Path(output_path).with_suffix('.temp.pdf'))
                
                # Move the page-broken PDF to temp file
                os.replace(output_path, temp_output)
                
                try:
                    # Open the page-broken PDF
                    doc = fitz.open(temp_output)
                    output_doc = fitz.open()  # New document for OCR results
                    
                    for page_num in range(len(doc)):
                        # Get page from page-broken PDF
                        page = doc[page_num]
                        pix = page.get_pixmap(matrix=fitz.Matrix(self.dpi/72, self.dpi/72))
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        
                        # Apply OCR
                        text = self._apply_ocr_to_image(img)
                        if text:
                            ocr_texts[page_num + 1] = text
                            logger.info(f"OCR completed for page {page_num + 1}")
                        
                        # Copy the page to output document
                        output_doc.insert_pdf(doc, from_page=page_num, to_page=page_num)
                    
                    # Save the final document
                    output_doc.save(output_path)
                    output_doc.close()
                    doc.close()
                    
                    # Clean up temp file
                    os.remove(temp_output)
                    
                    # Save OCR results to markdown
                    if ocr_texts:
                        md_path = str(Path(output_path).with_suffix('.md'))
                        with open(md_path, 'w', encoding='utf-8') as f:
                            f.write("# OCR Results\n\n")
                            for page_num, text in ocr_texts.items():
                                f.write(f"## Page {page_num}\n\n")
                                f.write(text + "\n\n")
                
                except Exception as e:
                    # If something goes wrong, restore the page-broken PDF
                    if os.path.exists(temp_output):
                        os.replace(temp_output, output_path)
                    raise e
            
            logger.info("Processing completed successfully!")
            return {
                'success': True,
                'message': 'Processing completed successfully',
                'original_pages': page_break_result['original_pages'],
                'processed_pages': page_break_result['processed_pages'],
                'ocr_applied': apply_ocr,
                'ocr_pages': len(ocr_texts) if apply_ocr else 0
            }
            
        except Exception as e:
            logger.error(f"Error processing PDF: {str(e)}")
            return {
                'success': False,
                'message': str(e),
                'original_pages': 0,
                'processed_pages': 0,
                'ocr_applied': False,
                'ocr_pages': 0
            }

    def apply_ocr_only(self, input_path: str) -> Dict:
        """Apply OCR to a PDF without page break processing"""
        try:
            page_texts = self._apply_ocr_to_pdf(input_path)
            
            if page_texts:
                # Save OCR results to markdown
                md_path = str(Path(input_path).with_suffix('.md'))
                with open(md_path, 'w', encoding='utf-8') as f:
                    f.write("# OCR Results\n\n")
                    for page_num, text in page_texts.items():
                        f.write(f"## Page {page_num}\n\n")
                        f.write(text + "\n\n")
                
                return {
                    'success': True,
                    'message': 'OCR completed successfully',
                    'ocr_pages': len(page_texts)
                }
            else:
                return {
                    'success': False,
                    'message': 'No text extracted from PDF',
                    'ocr_pages': 0
                }
                
        except Exception as e:
            logger.error(f"Error in OCR processing: {str(e)}")
            return {
                'success': False,
                'message': str(e),
                'ocr_pages': 0
            } 