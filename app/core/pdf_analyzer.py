import numpy as np
from PIL import Image
from typing import List, Tuple, Dict

class PDFAnalyzer:
    def __init__(self, dpi: int = 300, min_content_threshold: float = 0.3):
        self.dpi = dpi
        self.min_content_threshold = min_content_threshold

    def analyze_content_density(self, image: np.ndarray, window_size: int = 100) -> np.ndarray:
        """Analyze content density using rolling window"""
        if len(image.shape) == 3:
            gray = np.mean(image, axis=2)
        else:
            gray = image
            
        density = np.zeros(gray.shape[0])
        for i in range(gray.shape[0]):
            start = max(0, i - window_size // 2)
            end = min(gray.shape[0], i + window_size // 2)
            region = gray[start:end, :]
            density[i] = np.mean(region < 240)
            
        return density

    def find_break_points(self, density: np.ndarray, target_height_px: int) -> List[int]:
        """Find optimal page break points"""
        breaks = []
        current_pos = 0
        min_height = int(target_height_px * 0.8)
        max_height = int(target_height_px * 1.2)
        
        while current_pos < len(density):
            min_pos = int(current_pos + min_height)
            max_pos = int(min(len(density), current_pos + max_height))
            
            if max_pos - current_pos < min_height:
                break
            
            window = density[min_pos:max_pos]
            if len(window) == 0:
                break
            
            minima_indices = []
            for i in range(1, len(window) - 1):
                if window[i] < window[i-1] and window[i] < window[i+1] and window[i] < self.min_content_threshold:
                    minima_indices.append(i)
            
            if minima_indices:
                best_idx = min(minima_indices, key=lambda i: window[i])
                break_point = int(min_pos + best_idx)
                breaks.append(break_point)
                current_pos = break_point
            else:
                force_break = int(min_pos + (max_pos - min_pos) // 2)
                breaks.append(force_break)
                current_pos = force_break
        
        return breaks

    def detect_page_style(self, image: Image.Image) -> str:
        """Detect which Samsung Notes style is used"""
        gray = np.array(image.convert('L'))
        
        row_means = np.mean(gray, axis=1)
        horizontal_lines = []
        for i in range(1, len(row_means)-1):
            if row_means[i] < 240 and row_means[i-1] > 240 and row_means[i+1] > 240:
                horizontal_lines.append(i)
        
        col_means = np.mean(gray, axis=0)
        vertical_lines = []
        for i in range(1, len(col_means)-1):
            if col_means[i] < 240 and col_means[i-1] > 240 and col_means[i+1] > 240:
                vertical_lines.append(i)
        
        if len(horizontal_lines) > 0:
            if len(vertical_lines) > 1:
                return 'squared'
            elif len(vertical_lines) == 1 and vertical_lines[0] < image.width * 0.2:
                return 'margin_ruled'
            else:
                return 'ruled'
        
        return 'blank'

    def analyze_pdf_metrics(self, image: Image.Image) -> Dict:
        """Analyze PDF metrics for optimization"""
        density = self.analyze_content_density(np.array(image))
        metrics = {
            'mean_density': float(np.mean(density)),
            'std_density': float(np.std(density)),
            'max_density': float(np.max(density)),
            'min_density': float(np.min(density)),
            'style': self.detect_page_style(image),
            'suggested_window_size': self._suggest_window_size(density),
            'suggested_threshold': self._suggest_threshold(density)
        }
        return metrics

    def _suggest_window_size(self, density: np.ndarray) -> int:
        """Suggest optimal window size based on content distribution"""
        # Calculate auto-correlation to find natural content grouping
        corr = np.correlate(density, density, mode='full')
        mid = len(corr) // 2
        first_min = np.argmin(corr[mid:mid + 200]) + 1
        return max(50, min(200, first_min * 2))

    def _suggest_threshold(self, density: np.ndarray) -> float:
        """Suggest optimal content threshold based on density distribution"""
        return float(np.percentile(density, 25) * 1.5)  # 1.5x the 25th percentile 