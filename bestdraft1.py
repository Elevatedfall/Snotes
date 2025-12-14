import fitz  # PyMuPDF
from PIL import Image
import io
import sys
import os
import numpy as np
from typing import List, Tuple, Dict
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class PDFProcessor:
    def __init__(self, input_pdf: str, output_pdf: str, dpi: int = 300, 
                 margin: int = 50, min_content_threshold: float = 0.3):
        self.input_pdf = input_pdf
        self.output_pdf = output_pdf
        self.dpi = dpi
        self.margin = margin
        self.min_content_threshold = min_content_threshold
        logger.info(f"Initialized PDFProcessor with DPI={dpi}, margin={margin}")
        
    def _analyze_content_density(self, image: np.ndarray, window_size: int = 100) -> np.ndarray:
        """Analyze content density using rolling window - EXACT same logic from nuu_pro.py"""
        # Convert to grayscale if needed
        if len(image.shape) == 3:
            gray = np.mean(image, axis=2)
        else:
            gray = image
            
        # Calculate content density
        density = np.zeros(gray.shape[0])
        for i in range(gray.shape[0]):
            start = max(0, i - window_size // 2)
            end = min(gray.shape[0], i + window_size // 2)
            region = gray[start:end, :]
            density[i] = np.mean(region < 240)  # More sensitive threshold
            
        return density
    
    def _find_break_points(self, density: np.ndarray, target_height_px: int) -> List[int]:
        """Find optimal page break points - EXACT same logic from nuu_pro.py"""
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
            
            # Find local minima in density
            minima_indices = []
            for i in range(1, len(window) - 1):
                if window[i] < window[i-1] and window[i] < window[i+1] and window[i] < self.min_content_threshold:
                    minima_indices.append(i)
            
            if minima_indices:
                # Choose the deepest minimum
                best_idx = min(minima_indices, key=lambda i: window[i])
                break_point = int(min_pos + best_idx)
                breaks.append(break_point)
                current_pos = break_point
            else:
                # If no good break point, use target height
                force_break = int(min_pos + (max_pos - min_pos) // 2)
                breaks.append(force_break)
                current_pos = force_break
        
        return breaks

    def _normalize_page_sizes(self, pages: List[Image.Image], target_height: int) -> List[Image.Image]:
        """
        Normalize page sizes while preserving content integrity:
        1. Keep the exact content positioning from good breaks
        2. Only add padding where needed
        3. Distribute padding intelligently
        """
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
    
    def process(self) -> bool:
        """Main processing pipeline with size normalization"""
        try:
            # Open the input PDF
            doc = fitz.open(self.input_pdf)
            logger.info(f"Processing PDF with {len(doc)} pages...")
            
            # Get dimensions and set up scaling
            first_page = doc[0]
            page_width = first_page.rect.width
            page_height = first_page.rect.height
            scale = self.dpi / 72
            
            scaled_width = int(page_width * scale)
            scaled_height = int(page_height * scale)
            
            # Extract and combine pages
            logger.info("Extracting pages...")
            page_images = []
            total_height = 0
            
            for page_num in range(len(doc)):
                page = doc.load_page(page_num)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                page_images.append(img)
                total_height += img.height
                logger.debug(f"Extracted page {page_num+1}/{len(doc)}")
            
            # Create combined image
            logger.info("Creating combined image...")
            long_image = Image.new("RGB", (scaled_width, total_height), (255, 255, 255))
            y_position = 0
            for img in page_images:
                long_image.paste(img, (0, y_position))
                y_position += img.height
            
            # Analyze content density
            density = self._analyze_content_density(np.array(long_image))
            
            # Find break points using the original logic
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
            output_doc = fitz.open()
            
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
                new_page = output_doc.new_page(width=new_width, height=new_height)
                new_page.insert_image(new_page.rect, stream=img_bytes.getvalue())
            
            # Save the output PDF
            output_doc.save(self.output_pdf)
            output_doc.close()
            
            logger.info("Processing completed successfully!")
            return True
            
        except Exception as e:
            logger.error(f"Error processing PDF: {str(e)}")
            import traceback
            traceback.print_exc()
            return False

def main():
    """Main entry point"""
    if len(sys.argv) < 3:
        print("Usage: python nuu_pro_fixed.py input.pdf output.pdf [dpi] [margin] [min_content]")
        sys.exit(1)
    
    input_pdf = sys.argv[1]
    output_pdf = sys.argv[2]
    
    # Optional parameters
    dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    margin = int(sys.argv[4]) if len(sys.argv) > 4 else 50
    min_content = float(sys.argv[5]) if len(sys.argv) > 5 else 0.3
    
    processor = PDFProcessor(input_pdf, output_pdf, dpi, margin, min_content)
    success = processor.process()
    
    if success:
        print("\nProcessing completed successfully!")
        print(f"Output saved as: {output_pdf}")
    else:
        print("\nProcessing failed.")
        sys.exit(1)

if __name__ == "__main__":
    main() 