from PIL import Image, ImageDraw
from typing import Tuple, Dict

class PageStyle:
    """Samsung Notes page style definitions"""
    def __init__(self, name: str, line_spacing: int = 0, margin_left: int = 0, 
                 color: Tuple[int, int, int] = (200, 200, 200)):
        self.name = name
        self.line_spacing = line_spacing
        self.margin_left = margin_left
        self.color = color

class PageStyler:
    def __init__(self, dpi: int = 300):
        self.dpi = dpi
        self.styles = self._init_styles()

    def _init_styles(self) -> Dict[str, PageStyle]:
        """Initialize predefined Samsung Notes styles"""
        return {
            'ruled': PageStyle('ruled', 
                             line_spacing=int(35 * self.dpi/300)),
            'squared': PageStyle('squared', 
                               line_spacing=int(30 * self.dpi/300)),
            'blank': PageStyle('blank'),
            'margin_ruled': PageStyle('margin_ruled', 
                                    line_spacing=int(35 * self.dpi/300), 
                                    margin_left=int(100 * self.dpi/300))
        }

    def create_styled_background(self, width: int, height: int, style_name: str) -> Image.Image:
        """Create background with specified Samsung Notes style"""
        if style_name not in self.styles:
            style_name = 'blank'
            
        style = self.styles[style_name]
        background = Image.new("RGB", (width, height), (255, 255, 255))
        draw = ImageDraw.Draw(background)
        
        if style.line_spacing > 0:
            # Draw horizontal lines
            y = 0
            while y < height:
                draw.line([(0, y), (width, y)], fill=style.color, width=1)
                y += style.line_spacing
            
            # Draw margin line if needed
            if style.margin_left > 0:
                draw.line([(style.margin_left, 0), 
                          (style.margin_left, height)], 
                         fill=style.color, width=1)
            
            # Draw grid if squared
            if style_name == 'squared':
                x = 0
                while x < width:
                    draw.line([(x, 0), (x, height)], fill=style.color, width=1)
                    x += style.line_spacing
        
        return background

    def normalize_page_size(self, page: Image.Image, target_height: int, 
                          style_name: str) -> Image.Image:
        """Normalize page size while preserving content and style"""
        if page.height >= target_height:
            return page
            
        padding_needed = target_height - page.height
        new_page = self.create_styled_background(page.width, target_height, style_name)
        
        # Calculate padding distribution (1/3 at top, 2/3 at bottom)
        top_padding = padding_needed // 3
        
        # Paste original content
        new_page.paste(page, (0, top_padding))
        return new_page

    def get_style_info(self, style_name: str) -> Dict:
        """Get information about a specific style"""
        if style_name not in self.styles:
            style_name = 'blank'
            
        style = self.styles[style_name]
        return {
            'name': style.name,
            'line_spacing': style.line_spacing,
            'margin_left': style.margin_left,
            'color': style.color
        } 