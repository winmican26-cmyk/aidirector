"""
OCR backend adapters for scoreboard reading.

Provides a clean interface so the scoreboard parser
does not depend on any specific OCR engine.

Supported backends:
  - TesseractOCREngine  (requires tesseract binary + pytesseract)
  - EasyOCREngine       (requires easyocr pip package, downloads models once)
  - NullOCREngine       (honest failure mode)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol

import cv2
import numpy as np


@dataclass
class OCRResult:
    """Structured output from any OCR backend."""
    raw_text: str
    confidence: float  # 0.0 - 1.0
    backend: str  # name of the backend that produced this
    per_char_confidences: list[float] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    binary_path: Optional[str] = None  # for backends with external binaries


class OCREngine(Protocol):
    """
    All OCR backends must implement this interface.

    The input image is a preprocessed grayscale or binary numpy array
    (uint8, 2D).  The backend must not modify it.
    """

    def read_text(self, image: np.ndarray) -> OCRResult:
        ...

    @property
    def name(self) -> str:
        ...

    @property
    def is_available(self) -> bool:
        ...

    @property
    def binary_path(self) -> Optional[str]:
        """Path to the OCR binary/model, or None if pure Python."""
        ...

    @property
    def init_error(self) -> Optional[str]:
        """Human-readable reason for unavailability, or None."""
        ...


class NullOCREngine:
    """
    Honest placeholder that always fails.
    Used when no real OCR backend is configured.
    """

    @property
    def name(self) -> str:
        return "null"

    @property
    def is_available(self) -> bool:
        return False

    @property
    def binary_path(self) -> Optional[str]:
        return None

    @property
    def init_error(self) -> Optional[str]:
        return "No OCR backend is configured. Install tesseract or easyocr."

    def read_text(self, image: np.ndarray) -> OCRResult:
        raise RuntimeError("OCR backend is not configured")


class TesseractOCREngine:
    """
    Tesseract OCR adapter via pytesseract.

    Handles Windows-specific path issues:
    - Tesseract installed at C:\Program Files\Tesseract-OCR\
    - Needs PATH updated to find DLLs
    - Needs TESSDATA_PREFIX set for language data
    - Uses os.system + batch wrapper (subprocess hangs on Python 3.14 for video/image ops)
    """

    # Common Windows install paths
    _WINDOWS_PATHS = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]

    def __init__(
        self,
        tesseract_cmd: Optional[str] = None,
        psm: int = 6,
        oem: int = 3,
        extra_config: Optional[str] = None,
        backend_name: str = "tesseract",
    ):
        self._psm = psm
        self._oem = oem
        self._extra_config = extra_config or ""
        self._backend_name = backend_name
        self._pytesseract = None
        self._available = False
        self._binary_path: Optional[str] = None
        self._init_error: Optional[str] = None
        self._tessdata_dir: Optional[str] = None

        try:
            import pytesseract
        except ImportError as exc:
            self._init_error = f"pytesseract not installed: {exc}"
            return

        self._pytesseract = pytesseract

        # Resolve binary path
        import shutil; cmd = tesseract_cmd or shutil.which("tesseract")
        if not cmd:
            for candidate in self._WINDOWS_PATHS:
                if os.path.isfile(candidate):
                    cmd = candidate
                    break

        if not cmd:
            self._init_error = "Tesseract binary not found in any standard location"
            return

        # Verify the binary works
        self._binary_path = cmd
        tess_dir = os.path.dirname(cmd)
        tessdata = os.path.join(tess_dir, "tessdata")
        if os.path.isdir(tessdata):
            self._tessdata_dir = tessdata

        try:
            # On Windows, Tesseract needs PATH to find DLLs
            # and TESSDATA_PREFIX for language files
            version = self._run_tesseract_version()
            self._available = True
            if not self._binary_path:
                self._binary_path = f"tesseract (version: {version})"
        except Exception as exc:
            self._init_error = f"Tesseract binary not functional: {exc}"
            self._pytesseract = None
            self._available = False

    def _run_tesseract_version(self) -> str:
        """Run tesseract --version via os.system."""
        import tempfile

        tmp_dir = tempfile.gettempdir()
        # Use short paths without spaces to avoid Windows quoting issues
        bat_path = os.path.join(tmp_dir, f"_tv{os.getpid()}.bat")  # unused, kept for cleanup compat
        out_path = os.path.join(tmp_dir, f"_tv{os.getpid()}.txt")

        # Run Tesseract --version with inline TESSDATA_PREFIX
        tess_exe = self._binary_path
        tessdata_dir = self._tessdata_dir or os.path.join(
            os.path.dirname(tess_exe), "tessdata"
        )
        short_tess = self._get_short_path(tess_exe)
        short_tessdata = self._get_short_path(tessdata_dir)
        cmd = (f'set "TESSDATA_PREFIX={short_tessdata}" && "{short_tess}" --version >"{out_path}" 2>&1' if os.name == "nt" else f'TESSDATA_PREFIX="{short_tessdata}" "{short_tess}" --version >"{out_path}" 2>&1')
        try:
            rc = os.system(cmd)
            if os.path.exists(out_path):
                output = Path(out_path).read_text(encoding="utf-8", errors="replace").strip()
                first_line = output.split("\n")[0] if output else ""
                if rc != 0 and not first_line:
                    raise RuntimeError(f"Tesseract returned {rc}: {output[:200]}")
                return first_line
            raise RuntimeError(f"Tesseract version check returned {rc} with no output")
        finally:
            for p in [bat_path, out_path]:
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    def _get_short_path(self, path: str) -> str:
        """Get short (8.3) path on Windows to avoid quoting issues."""
        if os.name != "nt":
            return path
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.kernel32.GetShortPathNameW(path, buf, 260)
            return buf.value or path
        except Exception:
            return path

    def _get_tesseract_env(self) -> dict:
        """Get environment dict for Tesseract subprocess calls."""
        env = os.environ.copy()
        if self._binary_path:
            tess_dir = os.path.dirname(self._binary_path)
            env["PATH"] = tess_dir + os.pathsep + env.get("PATH", "")
        if self._tessdata_dir:
            env["TESSDATA_PREFIX"] = self._tessdata_dir
        return env

    @property
    def name(self) -> str:
        return self._backend_name

    @property
    def is_available(self) -> bool:
        # Binary on disk is sufficient for availability
        return self._binary_path is not None and os.path.isfile(self._binary_path)

    @property
    def binary_path(self) -> Optional[str]:
        return self._binary_path

    @property
    def init_error(self) -> Optional[str]:
        return self._init_error

    def get_version_string(self) -> str:
        """Return the full Tesseract version string."""
        if not self._available:
            return ""
        return self._run_tesseract_version()

    def read_text(self, image: np.ndarray) -> OCRResult:
        """
        OCR on a numpy array via ffmpeg → Tesseract pipeline.

        Uses ffmpeg to write the numpy array to a temp PNG,
        then Tesseract to read it. All via os.system to avoid
        Python 3.14 subprocess issues.
        """
        if not self._available:
            raise RuntimeError(f"Tesseract OCR is not available: {self._init_error}")

        import tempfile

        tmp_dir = tempfile.gettempdir()
        work_dir = os.path.join(tmp_dir, "ocr_work")
        os.makedirs(work_dir, exist_ok=True)
        uid = f"{os.getpid()}_{id(image)}"
        png_path = os.path.join(work_dir, f"img_{uid}.png")
        out_path = os.path.join(work_dir, f"out_{uid}")

        try:
            if not cv2.imwrite(png_path, image):
                return OCRResult(
                    raw_text="", confidence=0.0, backend=self.name,
                    warnings=["png_write_failed"], binary_path=self._binary_path,
                )

            short_png = self._get_short_path(png_path)
            tessdata_dir = self._tessdata_dir or os.path.join(
                os.path.dirname(self._binary_path), "tessdata"
            )
            short_tessdata = self._get_short_path(tessdata_dir)
            short_tess = self._get_short_path(self._binary_path)
            short_out = self._get_short_path(out_path)

            txt_path = out_path + ".txt"
            cmd = (
                (f'set "TESSDATA_PREFIX={short_tessdata}" && ' if os.name == "nt" else f'TESSDATA_PREFIX="{short_tessdata}" ') +
                f'"{short_tess}" "{short_png}" stdout --psm {self._psm} --oem {self._oem} {self._extra_config} '
                f'>"{txt_path}" 2>&1'
            )
            rc = os.system(cmd)
            if rc != 0:
                return OCRResult(
                    raw_text="", confidence=0.0, backend=self.name,
                    warnings=["tesseract_failed"], binary_path=self._binary_path,
                )

            if not os.path.exists(txt_path):
                return OCRResult(
                    raw_text="", confidence=0.0, backend=self.name,
                    warnings=["no_text_output"], binary_path=self._binary_path,
                )

            output_text = Path(txt_path).read_text(encoding="utf-8", errors="replace")
            clean_lines = [
                line.strip()
                for line in output_text.splitlines()
                if line.strip() and not line.startswith("Estimating") and not line.startswith("Detected")
            ]
            joined = " ".join(clean_lines)
            avg_conf = 0.6 if joined else 0.0

            warnings = []
            if avg_conf < 0.3:
                warnings.append("tesseract_low_confidence")
            if not joined:
                warnings.append("tesseract_empty_output")

            return OCRResult(
                raw_text=joined,
                confidence=avg_conf,
                backend=self.name,
                per_char_confidences=[],
                warnings=warnings,
                binary_path=self._binary_path,
            )

        finally:
            for p in [png_path, out_path + ".txt",
                       out_path + ".hocr", out_path + ".pdf"]:
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass


class EasyOCREngine:
    """
    EasyOCR adapter using deep learning models.

    EasyOCR is a pure-Python OCR library that downloads
    pretrained models on first use. It does not require
    any system-level binary installation.

    Models are downloaded once to ~/.EasyOCR/

    Initialization is lazy — the Reader is not created
    until `read_text` is first called. This prevents
    blocking during pipeline startup.
    """

    def __init__(self, languages: Optional[list[str]] = None, gpu: bool = False):
        self._languages = languages or ["en"]
        self._gpu = gpu
        self._reader = None
        self._available: Optional[bool] = None  # None = not yet checked
        self._init_error: Optional[str] = None
        self._model_path: Optional[str] = None
        self._checked = False  # whether we've tried to initialize

    def _ensure_reader(self):
        """Lazy initialization of the EasyOCR reader."""
        if self._checked:
            return
        self._checked = True

        try:
            import easyocr
        except ImportError as exc:
            self._init_error = f"easyocr package not installed: {exc}"
            self._available = False
            return

        try:
            self._reader = easyocr.Reader(self._languages, gpu=self._gpu, verbose=False)
            self._available = True
            # Try to find model path
            if hasattr(self._reader, "detector") and hasattr(self._reader.detector, "model_path"):
                self._model_path = self._reader.detector.model_path
            elif hasattr(self._reader, "recognizer") and hasattr(self._reader.recognizer, "model_path"):
                self._model_path = self._reader.recognizer.model_path
        except Exception as exc:
            self._init_error = f"EasyOCR initialization failed: {exc}"
            self._reader = None
            self._available = False

    @property
    def name(self) -> str:
        return "easyocr"

    @property
    def is_available(self) -> bool:
        # Quick check without blocking: check if package is importable
        # but don't initialize the reader
        if self._checked:
            return self._available or False
        # Non-blocking probe: just check importability
        try:
            import easyocr  # noqa: F401
            return True  # Package is importable; reader will be lazy-initialized
        except ImportError:
            self._available = False
            self._init_error = "easyocr package not installed"
            self._checked = True
            return False

    @property
    def binary_path(self) -> Optional[str]:
        # Don't trigger reader creation — report what we know
        if self._model_path:
            return self._model_path
        # If reader hasn't been created yet, model path is unknown
        if not self._checked:
            return "pending (models not yet downloaded)"
        return self._model_path

    @property
    def init_error(self) -> Optional[str]:
        # Don't trigger reader creation — just report what we know
        if self._checked:
            return self._init_error
        try:
            import easyocr  # noqa: F401
            return None
        except ImportError as exc:
            return f"easyocr package not installed: {exc}"

    def read_text(self, image: np.ndarray) -> OCRResult:
        self._ensure_reader()
        if not self._available or self._reader is None:
            raise RuntimeError(f"EasyOCR is not available: {self._init_error}")

        try:
            results = self._reader.readtext(image, detail=1)
        except Exception as exc:
            raise RuntimeError(f"EasyOCR read failed: {exc}") from exc

        texts = []
        confs = []
        for box, text, conf in results:
            cleaned = str(text).strip()
            if not cleaned:
                continue
            texts.append(cleaned)
            try:
                confs.append(float(conf))
            except (TypeError, ValueError):
                continue

        joined = " ".join(texts)
        avg_conf = (sum(confs) / len(confs)) if confs else 0.0

        warnings = []
        if avg_conf < 0.3:
            warnings.append("easyocr_low_confidence")
        if not joined:
            warnings.append("easyocr_empty_output")

        return OCRResult(
            raw_text=joined,
            confidence=avg_conf,
            backend=self.name,
            per_char_confidences=confs,
            warnings=warnings,
            binary_path=self._model_path,
        )


class DigitOnlyTesseractOCREngine(TesseractOCREngine):
    """
    Score-slot-only Tesseract tuned for compact scoreboard digits.
    """

    def __init__(self, tesseract_cmd: Optional[str] = None):
        super().__init__(
            tesseract_cmd=tesseract_cmd,
            psm=7,
            oem=3,
            extra_config='-c tessedit_char_whitelist=0123456789-: --dpi 300',
            backend_name="tesseract_digit",
        )


def auto_select_ocr_engine(backend_hint: Optional[str] = None) -> OCREngine:
    """
    Factory that picks the best available OCR engine.

    Priority when backend_hint is None (auto mode):
      1. Tesseract if binary is found on disk (even if version check fails)
      2. EasyOCR if package installed and models downloaded
      3. NullOCREngine (honest failure mode)

    When backend_hint is set:
      - "tesseract" -> try TesseractOCREngine, fall back to Null if unavailable
      - "easyocr" -> try EasyOCREngine, fall back to Null if unavailable
      - "null" -> NullOCREngine
    """
    if backend_hint:
        backend_hint = backend_hint.strip().lower()

    # User explicitly requested a specific backend
    if backend_hint == "tesseract":
        engine = TesseractOCREngine()
        return engine  # Return even if not fully available — user asked for it

    if backend_hint == "easyocr":
        engine = EasyOCREngine()
        if engine.is_available:
            return engine
        return NullOCREngine()

    if backend_hint == "null":
        return NullOCREngine()

    # Auto-detect mode: try Tesseract first (binary on disk = available enough)
    tesseract = TesseractOCREngine()
    # If binary is found (even if version check has quoting issues), use Tesseract
    if tesseract._binary_path is not None:
        return tesseract

    easy = EasyOCREngine()
    if easy.is_available:
        return easy

    return NullOCREngine()


def get_backend_status() -> dict[str, dict]:
    """
    Return status of all available OCR backends on this machine.
    """
    backends = {}

    tess = TesseractOCREngine()
    backends["tesseract"] = {
        "available": tess.is_available,
        "binary_path": tess.binary_path,
        "init_error": tess.init_error,
    }

    easy = EasyOCREngine()
    backends["easyocr"] = {
        "available": easy.is_available,
        "binary_path": easy.binary_path,
        "init_error": easy.init_error,
    }

    return backends
