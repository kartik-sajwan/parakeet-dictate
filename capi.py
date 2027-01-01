"""capi.py - thin ctypes wrapper around libparakeet, the C API of parakeet.cpp.

Build the library once:
    cmake -B build-shared -DPARAKEET_SHARED=ON && cmake --build build-shared -j

    model = Parakeet("libparakeet.dylib", "model.gguf")
    s = model.stream_begin("en")                        # streaming models only (model.can_stream)
    text, eou = model.feed(s, to_floats(int16_bytes))    # newly finalized text, did <EOU> fire
    text = model.finalize(s)
    model.stream_free(s)
    model.transcribe(to_floats(int16_bytes), "en")      # any model: the whole utterance at once
    model.close()

A model is not thread-safe: use it from one thread at a time.
"""
import ctypes
import os
from array import array
from ctypes import POINTER, byref, c_char_p, c_int, c_void_p

KIND_ASR = 1       # PARAKEET_MODEL_KIND_ASR
STREAM_NONE = 0    # PARAKEET_STREAM_KIND_NONE: an offline-only model
CAP_EOU = 1        # PARAKEET_STREAM_CAP_EOU_EVENTS
EVENT_EOU = 1      # PARAKEET_EVENT_EOU (bit 0 of the flags returned by stream_feed)
MIN_ABI = 5        # from ABI v5 stream_feed reports <EOU> and <EOB> as separate bits
RATE = 16000


def to_floats(pcm):
    """16 kHz mono int16 little-endian bytes -> array('f') with samples in [-1, 1)."""
    ints = array("h")
    ints.frombytes(pcm)
    return array("f", [v / 32768.0 for v in ints])


def silence(seconds):
    return array("f", [0.0]) * int(seconds * RATE)


class Parakeet:
    def __init__(self, lib_path, model_path):
        if hasattr(os, "add_dll_directory"):  # Windows: the library's own DLLs sit next to it
            os.add_dll_directory(os.path.dirname(os.path.abspath(lib_path)))
        lib = self.lib = ctypes.CDLL(lib_path)
        for name, restype, argtypes in (
            ("parakeet_capi_abi_version", c_int, []),
            ("parakeet_capi_load", c_void_p, [c_char_p]),
            ("parakeet_capi_load_error", c_char_p, []),
            ("parakeet_capi_free", None, [c_void_p]),
            ("parakeet_capi_free_string", None, [c_void_p]),
            ("parakeet_capi_last_error", c_char_p, [c_void_p]),
            ("parakeet_capi_stream_begin_lang", c_void_p, [c_void_p, c_char_p]),
            ("parakeet_capi_stream_feed", c_void_p, [c_void_p, c_void_p, c_int, POINTER(c_int)]),
            ("parakeet_capi_stream_finalize", c_void_p, [c_void_p]),
            ("parakeet_capi_stream_free", None, [c_void_p]),
            ("parakeet_capi_transcribe_pcm_lang", c_void_p,
             [c_void_p, c_void_p, c_int, c_int, c_int, c_char_p]),
        ):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = restype, argtypes
        abi = lib.parakeet_capi_abi_version()
        if abi < MIN_ABI:
            raise RuntimeError("libparakeet has ABI %d, need %d or newer: update and rebuild parakeet.cpp"
                               % (abi, MIN_ABI))
        self.ctx = lib.parakeet_capi_load(os.fsencode(model_path))
        if not self.ctx:
            raise RuntimeError("cannot load %s: %s"
                               % (model_path, lib.parakeet_capi_load_error().decode("utf-8", "replace")))
        kind = self._int_fn("parakeet_capi_model_kind")
        if kind is not None and kind(self.ctx) != KIND_ASR:
            self.close()
            raise RuntimeError("%s is not a speech recognition model" % os.path.basename(model_path))
        stream_kind = self._int_fn("parakeet_capi_stream_kind")
        if stream_kind is not None:
            self.can_stream = stream_kind(self.ctx) != STREAM_NONE
        else:  # older library: try to open a stream
            s = lib.parakeet_capi_stream_begin_lang(self.ctx, None)
            lib.parakeet_capi_stream_free(s)
            self.can_stream = bool(s)
        caps = self._int_fn("parakeet_capi_stream_caps")
        self.has_eou = bool(caps(self.ctx) & CAP_EOU) if caps is not None else self.can_stream

    def _int_fn(self, name):
        """An `int f(const parakeet_ctx*)` entry point that older libraries may lack."""
        fn = getattr(self.lib, name, None)
        if fn is not None:
            fn.restype, fn.argtypes = c_int, [c_void_p]
        return fn

    def error(self):
        return (self.lib.parakeet_capi_last_error(self.ctx) or b"unknown error").decode("utf-8", "replace")

    def _take(self, ptr):
        """Copy and free a malloc'd C string; NULL means an error."""
        if not ptr:
            raise RuntimeError(self.error())
        try:
            return ctypes.string_at(ptr).decode("utf-8", "replace")
        finally:
            self.lib.parakeet_capi_free_string(ptr)

    @staticmethod
    def _lang(lang):
        return lang.encode() if lang else None  # None: the model's default language

    def _live(self):
        if not self.ctx:
            raise RuntimeError("the model is closed")

    def stream_begin(self, lang=""):
        self._live()
        s = self.lib.parakeet_capi_stream_begin_lang(self.ctx, self._lang(lang))
        if not s:
            raise RuntimeError(self.error())
        return s

    def feed(self, stream, floats):
        """Feed 16 kHz mono floats -> (newly finalized text, whether <EOU> fired)."""
        addr, n = floats.buffer_info()
        if n == 0:
            return "", False
        eou = c_int(0)
        text = self._take(self.lib.parakeet_capi_stream_feed(stream, addr, n, byref(eou)))
        return text, bool(eou.value & EVENT_EOU)

    def finalize(self, stream):
        return self._take(self.lib.parakeet_capi_stream_finalize(stream))

    def stream_free(self, stream):
        self.lib.parakeet_capi_stream_free(stream)

    def transcribe(self, floats, lang=""):
        self._live()
        addr, n = floats.buffer_info()
        return self._take(self.lib.parakeet_capi_transcribe_pcm_lang(
            self.ctx, addr, n, RATE, 0, self._lang(lang)))

    def close(self):
        if self.ctx:
            self.lib.parakeet_capi_free(self.ctx)
            self.ctx = None