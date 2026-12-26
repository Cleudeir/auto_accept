import os
import logging
import hashlib
import cv2
import numpy as np
import pyautogui
import platform
import unicodedata
from PIL import Image
from skimage.metrics import structural_similarity as ssim
from typing import Tuple, Optional, Dict, List
from models.window_model import WindowModel
import psutil
from utils import get_resource_path

# OCR is optional at runtime: without it the app still works, it just cannot
# certify the text of the match-found dialog.
try:
    import pytesseract
except Exception:  # pragma: no cover - depends on the environment
    pytesseract = None

# Windows-specific imports with platform check
if platform.system() == "Windows":
    try:
        import pygetwindow as gw
        import win32gui
        import win32process
    except Exception:
        gw = None
        win32gui = None
        win32process = None
else:
    # Stubs for non-Windows platforms
    gw = None
    win32gui = None
    win32process = None


class DetectionModel:
    """Model for handling image detection and comparison logic"""

    def __init__(
        self, screenshot_model=None, score_threshold: float = 0.7, config_model=None
    ):
        self.logger = logging.getLogger("Dota2AutoAccept.DetectionModel")
        self.reference_images = self._load_reference_images()
        self.screenshot_model = screenshot_model
        self.ocr_cache = {}
        self.config_model = config_model
        # Use threshold from config if available, otherwise use the passed parameter
        if config_model and hasattr(config_model, "detection_threshold"):
            self.score_threshold = config_model.detection_threshold
        else:
            self.score_threshold = score_threshold
        self.window_model = WindowModel(config_model)  # Enhanced window management
        self.dota2_monitor = None  # Track which monitor Dota 2 is on
        self.monitor_screenshots = {}  # Cache for monitor screenshots
        self._tesseract_ready = None  # None = not probed yet
        self._tesseract_langs = None

    def _setup_tessdata_dir(self):
        """Point tesseract at the bundled language data when available.

        The project's `bin/tessdata` folder ships `eng` and `por`, so OCR works
        without writing to the Program Files installation and travels inside
        the PyInstaller bundle.
        """
        tessdata_dir = os.path.join(get_resource_path("bin"), "tessdata")
        if os.path.isdir(tessdata_dir):
            os.environ["TESSDATA_PREFIX"] = tessdata_dir
            return True
        return False

    def set_score_threshold(self, threshold: float):
        """Set the threshold for highest_score detection"""
        self.score_threshold = threshold
        # Also update the config model if available
        if self.config_model:
            self.config_model.detection_threshold = threshold

    # Types that are centered dialogs/popups (compare only the centre region
    # instead of the whole screen, which varies with the lobby background).
    # All popups/dialogs are centered on screen, so compare only the
    # central region for every reference type instead of the whole screen.
    _CENTER_CROP_TYPES = {"dota", "dota2_plus", "read_check", "ad", "10min", "long_wait"}
    # Percentage of image to keep from center (width%, height%)
    _CENTER_CROP_W = 0.42
    _CENTER_CROP_H = 0.45

    def _crop_center(self, img: Image.Image, w_pct: float = None, h_pct: float = None) -> Image.Image:
        """Crop and return only the center region of an image.

        The match-accept dialog (YOUR GAME IS READY / ACEITAR) is always
        centred on screen.  Comparing only this region avoids false positives
        from friend-request popups or lobby invites that appear at the edges.
        """
        if w_pct is None:
            w_pct = self._CENTER_CROP_W
        if h_pct is None:
            h_pct = self._CENTER_CROP_H

        w, h = img.size
        new_w = int(w * w_pct)
        new_h = int(h * h_pct)
        left = (w - new_w) // 2
        top = (h - new_h) // 2
        return img.crop((left, top, left + new_w, top + new_h))

    # ------------------------------------------------------------------
    # OCR validation of the match-found dialog
    # ------------------------------------------------------------------
    # The dialog used for OCR is a bit wider than the SSIM crop so the title
    # text ("PARTIDA ENCONTRADA" / "YOUR GAME IS READY") is included, while
    # still excluding the screen corners where friend-request and party-invite
    # popups usually appear.
    _OCR_CROP_W = 0.60
    _OCR_CROP_H = 0.60
    # Cap the width handed to tesseract: the popup text is large, so a smaller
    # image keeps OCR fast enough for the 1s detection loop.
    _OCR_MAX_WIDTH = 1100
    _OCR_CACHE_LIMIT = 16

    def _normalize_ocr_text(self, text: str) -> str:
        """Lowercase, strip accents and collapse whitespace for comparison."""
        if not text:
            return ""
        decomposed = unicodedata.normalize("NFKD", text)
        without_accents = "".join(
            ch for ch in decomposed if not unicodedata.combining(ch)
        )
        return " ".join(without_accents.lower().split())

    def _get_tesseract_langs(self) -> Optional[str]:
        """Return the best available language string, probing once."""
        if self._tesseract_langs is not None:
            return self._tesseract_langs or None

        self._tesseract_langs = ""
        try:
            available = set(pytesseract.get_languages(config=""))
        except Exception:
            available = set()

        chosen = []
        # Portuguese first: it is the client language this app is built for and
        # its traineddata also reads the English fallback text well.
        for lang in ("por", "eng"):
            if lang in available:
                chosen.append(lang)
        if not chosen and "eng" in available:
            chosen.append("eng")

        self._tesseract_langs = "+".join(chosen)
        return self._tesseract_langs or None

    def _is_tesseract_ready(self) -> bool:
        """Check once that the tesseract binary can actually be executed."""
        if self._tesseract_ready is not None:
            return self._tesseract_ready

        self._tesseract_ready = False
        if pytesseract is None:
            self.logger.warning(
                "pytesseract is not installed - OCR validation of the match "
                "screen is unavailable."
            )
            return False

        try:
            cmd = getattr(self.config_model, "ocr_tesseract_cmd", "") if self.config_model else ""
            if cmd:
                pytesseract.pytesseract.tesseract_cmd = cmd
            self._setup_tessdata_dir()
            lang = self._get_tesseract_langs()
            pytesseract.get_tesseract_version()
            self._tesseract_ready = True
            self.logger.info(f"OCR validation enabled (tesseract, lang={lang or 'default'})")
        except Exception as e:
            self.logger.warning(
                f"Tesseract binary is not usable ({e}). Install Tesseract OCR "
                "and set 'ocr_tesseract_cmd' in config.json to enable match "
                "text validation."
            )
        return self._tesseract_ready

    def _ocr_match_dialog_text(self, img: Image.Image) -> Optional[str]:
        """Run OCR over the centred dialog, returning None when unavailable.

        Results are cached by the pixel signature of the dialog, so an unchanged
        popup is only read once.  There is deliberately no time-based reuse:
        a different dialog showing up shortly after a real match must never
        inherit the previous verdict.
        """
        if img is None:
            return None

        cropped = self._crop_center(img, self._OCR_CROP_W, self._OCR_CROP_H)
        if cropped.mode != "L":
            cropped = cropped.convert("L")
        if cropped.width > self._OCR_MAX_WIDTH:
            new_height = max(1, int(cropped.height * self._OCR_MAX_WIDTH / cropped.width))
            cropped = cropped.resize(
                (self._OCR_MAX_WIDTH, new_height), Image.Resampling.LANCZOS
            )

        signature = hashlib.md5(cropped.tobytes()).hexdigest()
        if signature in self.ocr_cache:
            return self.ocr_cache[signature]

        lang = self._get_tesseract_langs()
        text = pytesseract.image_to_string(cropped, lang=lang or "eng", config="--psm 6")

        if len(self.ocr_cache) >= self._OCR_CACHE_LIMIT:
            self.ocr_cache.pop(next(iter(self.ocr_cache)))
        self.ocr_cache[signature] = text
        return text

    def _find_keywords(self, text: str, keywords) -> List[str]:
        """Return the keywords present in the normalized text."""
        if not text:
            return []
        hits = []
        for keyword in keywords or []:
            normalized_keyword = self._normalize_ocr_text(str(keyword))
            if normalized_keyword and normalized_keyword in text:
                hits.append(normalized_keyword)
        return hits

    def validate_match_screen_text(self, img: Image.Image) -> Tuple[bool, str]:
        """Certify that the centred dialog really is the match-found screen.

        The accept button text ("Aceitar" / "Accept") is not enough: friend
        requests and party invites also offer "Aceitar".  So the dialog must
        additionally carry match-specific wording, and must not look like a
        friend/party invite.

        Returns (accepted, reason).  When the text was read successfully a
        rejection is always honoured.  When no verdict could be produced at all
        (tesseract missing, empty read) the `ocr_required` config decides.
        """
        ocr_enabled = (
            self.config_model.ocr_validation_enabled if self.config_model else True
        )
        if not ocr_enabled:
            return True, "ocr_validation_enabled is off"

        ocr_required = self.config_model.ocr_required if self.config_model else False

        if not self._is_tesseract_ready():
            if ocr_required:
                return False, "tesseract unavailable and ocr_required is on"
            return True, "tesseract unavailable - accepted without text check"

        try:
            raw_text = self._ocr_match_dialog_text(img)
        except Exception as e:
            self.logger.warning(f"OCR failed on the match dialog: {e}")
            raw_text = None

        text = self._normalize_ocr_text(raw_text or "")
        if not text:
            if ocr_required:
                return False, "OCR returned no readable text"
            self.logger.warning(
                "OCR returned no readable text for the match dialog - "
                "accepted without text check."
            )
            return True, "no readable text - accepted without check"

        reject_keywords = (
            self.config_model.ocr_reject_keywords if self.config_model else []
        )
        match_keywords = (
            self.config_model.ocr_match_keywords if self.config_model else []
        )

        rejected = self._find_keywords(text, reject_keywords)
        if rejected:
            return False, f"rejected by keyword(s): {', '.join(rejected)}"

        confirmed = self._find_keywords(text, match_keywords)
        if confirmed:
            return True, f"confirmed by keyword(s): {', '.join(confirmed)}"

        return False, f"no match keyword in dialog text: {raw_text.strip()[:120]!r}"

    def _click_dota_relative(self, x_ratio: float, y_ratio: float) -> bool:
        """Click at a relative position of the Dota 2 window.

        Using the window rect (instead of the primary screen size) keeps the
        click on the same monitor as the game when Dota 2 runs on a secondary
        display.
        """
        rect = self.window_model.get_dota2_window_rect()
        if rect:
            left, top, width, height = rect
        else:
            screen_w, screen_h = pyautogui.size()
            left, top, width, height = 0, 0, screen_w, screen_h

        x = int(left + width * x_ratio)
        y = int(top + height * y_ratio)
        pyautogui.click(x, y)
        return True

    def _load_reference_images(self) -> dict:
        """Load reference images for detection"""
        base_path = get_resource_path("bin")
        references = {
            "dota": os.path.join(base_path, "dota.png"),
            "dota2_plus": os.path.join(base_path, "dota_plus.png"),
            "read_check": os.path.join(base_path, "read_check.jpg"),
            "ad": os.path.join(base_path, "AD.png"),
            "10min": os.path.join(base_path, "10min.png"),
            "long_wait": os.path.join(base_path, "long_wait.png"),
        }
        for name, path in references.items():
            if not os.path.exists(path):
                pass
        return references

    def compare_images_file(self, img1_path: str, img2_path: str) -> float:
        """Compare two image files and return similarity score"""
        try:
            img1 = cv2.imread(img1_path)
            img2 = cv2.imread(img2_path)

            if img1 is None or img2 is None:
                return 0.0

            img1_gray = cv2.cvtColor(img1, cv2.COLOR_BGR2GRAY)
            img2_gray = cv2.cvtColor(img2, cv2.COLOR_BGR2GRAY)

            if img1_gray.shape != img2_gray.shape:
                img2_gray = cv2.resize(
                    img2_gray, (img1_gray.shape[1], img1_gray.shape[0])
                )

            score, _ = ssim(img1_gray, img2_gray, full=True)
            return score
        except Exception as e:
            return 0.0

    def compare_image_with_reference(self, img: Image.Image, ref_path: str, center_crop: bool = False) -> float:
        try:
            # When center_crop is True, compare only the central region of
            # both images.  This is used for match-accept detection to avoid
            # confusing it with friend requests or other edge popups.
            if center_crop:
                img = self._crop_center(img)

            # Load reference image using PIL to avoid OpenCV color space issues
            ref_pil = Image.open(ref_path)
            if center_crop:
                ref_pil = self._crop_center(ref_pil)

            # Ensure both images have the same size - resize reference to match input image
            if ref_pil.size != img.size:
                ref_pil = ref_pil.resize(img.size, Image.Resampling.LANCZOS)

            # Equalize image channels - convert both to RGB to ensure same number of channels
            if img.mode != "RGB":
                img = img.convert("RGB")
            if ref_pil.mode != "RGB":
                ref_pil = ref_pil.convert("RGB")

            # Convert PIL Images to numpy arrays (raw data)
            img_np = np.array(img)
            ref_np = np.array(ref_pil)

            # Verify both arrays have the same shape (should be guaranteed now)
            if img_np.shape != ref_np.shape:
                return 0.0

            # Compute SSIM on raw color images without any color space conversion
            score, _ = ssim(img_np, ref_np, full=True, channel_axis=2)

            return score
        except Exception as e:
            return 0.0

    def detect_match_in_image(self, img: Image.Image) -> str:
        """
        Detect reference patterns in the given image
        Returns the name of the reference image with the highest score
        """
        scores = {}
        for name, ref_path in self.reference_images.items():
            if os.path.exists(ref_path):
                use_center = name in self._CENTER_CROP_TYPES
                score = self.compare_image_with_reference(img, ref_path, center_crop=use_center)
                scores[name] = score
            else:
                scores[name] = 0.0
        if scores:
            highest_score_name = max(scores, key=scores.get)
            highest_score = scores[highest_score_name]
            if highest_score >= self.score_threshold:
                return highest_score_name
        return "none"

    def detect_match_in_image_with_score(self, img: Image.Image) -> Tuple[str, float]:
        """
        Detect reference patterns in the given image.
        Returns (name, score) of the reference image with the highest score.

        For match-accept types (dota, dota2_plus) only the centre region of
        the screenshot is compared, so that friend-request popups or lobby
        invites at the edges do not cause false positives.
        """
        scores = {}
        for name, ref_path in self.reference_images.items():
            if os.path.exists(ref_path):
                use_center = name in self._CENTER_CROP_TYPES
                score = self.compare_image_with_reference(img, ref_path, center_crop=use_center)
                scores[name] = score
            else:
                scores[name] = 0.0
        if scores:
            highest_score_name = max(scores, key=scores.get)
            highest_score = scores[highest_score_name]
            if highest_score >= self.score_threshold:
                return highest_score_name, highest_score
            else:
                return "none", highest_score
        return "none", 0.0

    def send_enter_key(self):
        """Send Enter key press"""
        try:
            pyautogui.press("enter")
        except Exception as e:
            pass

    def process_detection_result(self, highest_match: str, img: Optional[Image.Image] = None) -> str:
        """Process detection results and return action taken

        `img` is the screenshot that produced `highest_match`. It is required
        for match-found screens, where the dialog text must be read by OCR
        before pressing the accept key.
        """
        action = "none"

        # Check if auto-focus is enabled
        should_focus = (
            self.config_model.auto_focus_on_detection if self.config_model else True
        )
        # When enabled: briefly focus Dota 2 to perform the action (via standard
        # pyautogui input), then give focus back to the app the user was using.
        # No PostMessage / message injection is used.
        brief_focus = (
            self.config_model.brief_focus_then_restore if self.config_model else True
        )
        prev_focus_hwnd = None

        if should_focus:
            if brief_focus:
                # Remember the app the user was using so focus can be restored
                prev_focus_hwnd = self.window_model.get_foreground_window()
            focus_success = self.focus_dota2_window_enhanced()

        if highest_match == "read_check":
            pyautogui.press("enter")
            action = "read_check_detected"
        elif highest_match in ["dota", "dota2_plus"]:
            # Certify the centred dialog really is the match-found screen.
            # "Aceitar"/"Accept" alone also appears on friend requests and
            # party invites, which must not be pressed.
            accepted, reason = self.validate_match_screen_text(img)
            if not accepted:
                self.logger.info(
                    f"Match accept skipped - dialog text did not certify a "
                    f"match ({reason})."
                )
                action = "match_rejected_by_text"
            else:
                pyautogui.press("enter")
                action = "match_detected"
                self.logger.info(f"Match accepted: {reason}")
        elif highest_match == "ad":
            action = "ad_detected"
        elif highest_match == "10min":
            import time
            time.sleep(0.3)
            self._click_dota_relative(0.485, 0.565)
            action = "10min_ok_clicked"
        elif highest_match == "long_wait":
            import time
            time.sleep(0.3)
            self._click_dota_relative(0.485, 0.565)
            action = "long_wait_ok_clicked"

        # Give focus back to the app the user was using
        if brief_focus and prev_focus_hwnd:
            restored = self.window_model.restore_focus_to_window(prev_focus_hwnd)

        return action

    def focus_dota2_window_enhanced(self) -> bool:
        """Enhanced Dota 2 window focusing with multiple strategies"""
        return self.window_model.focus_dota2_window_enhanced()

    def focus_dota2_window(self):
        """Legacy method - now uses enhanced focusing as fallback"""
        try:
            # Try enhanced method first
            if self.focus_dota2_window_enhanced():
                return

            # Fallback to original simple method
            dota_window = gw.getWindowsWithTitle("Dota 2")[0]
            if dota_window.isMinimized:
                dota_window.restore()
            dota_window.activate()
        except Exception as e:
            pass

    def get_dota2_window_debug_info(self) -> dict:
        """Get debugging information about Dota 2 windows"""
        return {
            "processes": self.window_model.get_dota2_processes(),
            "windows": self.window_model.get_dota2_windows(),
            "all_related": self.window_model.list_all_dota2_related_windows(),
        }

    def find_dota2_monitor(self) -> Optional[int]:
        """
        Find which monitor Dota 2 is running on
        Returns monitor number (0-based) or None if not found
        """
        try:
            # Get all monitors
            monitors = pyautogui.getAllMonitors()

            # Try to find Dota 2 window
            dota_windows = gw.getWindowsWithTitle("Dota 2")
            if not dota_windows:
                return None

            dota_window = dota_windows[0]

            # Determine which monitor contains the Dota 2 window
            window_center_x = dota_window.left + dota_window.width // 2
            window_center_y = dota_window.top + dota_window.height // 2

            for i, monitor in enumerate(monitors):
                if (
                    monitor.left <= window_center_x < monitor.left + monitor.width
                    and monitor.top <= window_center_y < monitor.top + monitor.height
                ):
                    self.dota2_monitor = i
                    return i

            self.dota2_monitor = 0
            return 0

        except Exception as e:
            return None

    def is_dota2_running(self) -> bool:
        """
        Check if Dota 2 process is running
        Returns True if Dota 2 is running, False otherwise
        """
        try:
            for process in psutil.process_iter(["pid", "name"]):
                if "dota2" in process.info["name"].lower():
                    return True
            return False
        except Exception as e:
            return False

    def capture_monitor_screenshot(
        self, monitor_number: Optional[int] = None
    ) -> Optional[Image.Image]:
        """
        Capture screenshot from specific monitor
        If monitor_number is None, uses the monitor where Dota 2 is running
        """
        try:
            if monitor_number is None:
                monitor_number = self.find_dota2_monitor()
                if monitor_number is None:
                    return None

            monitors = pyautogui.getAllMonitors()
            if monitor_number >= len(monitors):
                return None

            monitor = monitors[monitor_number]

            # Capture screenshot from specific monitor
            screenshot = pyautogui.screenshot(
                region=(monitor.left, monitor.top, monitor.width, monitor.height)
            )

            # Cache the screenshot
            self.monitor_screenshots[monitor_number] = screenshot

            return screenshot

        except Exception as e:
            return None

    def get_dota2_monitor_info(self) -> Dict:
        """
        Get comprehensive information about Dota 2 monitoring
        """
        info = {
            "is_running": self.is_dota2_running(),
            "monitor_number": self.find_dota2_monitor(),
            "available_monitors": len(pyautogui.getAllMonitors()),
            "monitors": [],
            "window_info": None,
        }

        # Add monitor details
        for i, monitor in enumerate(pyautogui.getAllMonitors()):
            info["monitors"].append(
                {
                    "number": i,
                    "left": monitor.left,
                    "top": monitor.top,
                    "width": monitor.width,
                    "height": monitor.height,
                    "is_dota2_monitor": i == info["monitor_number"],
                }
            )

        # Add window info if Dota 2 is found
        try:
            dota_windows = gw.getWindowsWithTitle("Dota 2")
            if dota_windows:
                window = dota_windows[0]
                info["window_info"] = {
                    "title": window.title,
                    "left": window.left,
                    "top": window.top,
                    "width": window.width,
                    "height": window.height,
                    "is_minimized": window.isMinimized,
                    "is_maximized": window.isMaximized,
                }
        except:
            pass

        return info

    def print_dota2_monitor_status(self):
        """
        Print detailed status about Dota 2 monitoring
        """
        pass
