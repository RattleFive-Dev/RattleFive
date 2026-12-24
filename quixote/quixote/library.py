"""What Quixote takes on trust: the parts of Python itself that can't reach the network, files, other programs or environment variables,
and that never hand out anything that can. Everything not listed here is refused. The prover and the checker share only this file.
"""
import importlib
import types

# module: names. "*" is everything the module makes public, apart from other modules; after "-" come the exceptions and why they're left out
_TABLE = """
math * | cmath * | numbers * | decimal * | fractions * | statistics * | itertools * | bisect * | heapq * | array array ArrayType typecodes | struct * | binascii * | zlib * | errno *
unicodedata * | stringprep * | textwrap * | difflib * | keyword * | colorsys * | graphlib * | html * | html.entities * | base64 * | hmac * | hashlib * | calendar * - main | datetime *
time * - tzset | re * | fnmatch * | secrets token_bytes token_hex token_urlsafe randbelow choice compare_digest | abc * | enum * - global_enum | contextlib * - redirect_stdout redirect_stderr chdir | random * - SystemRandom | ipaddress * | json * | json.decoder JSONDecodeError JSONDecoder | json.encoder JSONEncoder | urllib.parse *
collections * - UserDict | collections.abc * | reprlib * | weakref * - finalize | __future__ * | token * | html.parser * | http HTTPStatus HTTPMethod
operator * - attrgetter methodcaller | functools * - singledispatch singledispatchmethod update_wrapper | string * - Formatter | typing * - get_type_hints ForwardRef
contextvars ContextVar Token | threading Lock RLock local Event Condition Semaphore BoundedSemaphore get_ident
ast * - main dump iter_fields contextmanager nullcontext | uuid UUID uuid3 uuid4 uuid5 SafeUUID NAMESPACE_DNS NAMESPACE_URL NAMESPACE_OID NAMESPACE_X500 | gzip compress decompress | bz2 compress decompress | lzma compress decompress LZMAError
types SimpleNamespace MappingProxyType TracebackType GeneratorType CoroutineType AsyncGeneratorType FunctionType LambdaType MethodType BuiltinFunctionType BuiltinMethodType ModuleType GenericAlias UnionType NoneType EllipsisType NotImplementedType DynamicClassAttribute MemberDescriptorType GetSetDescriptorType WrapperDescriptorType MethodWrapperType
io StringIO BytesIO IOBase RawIOBase BufferedIOBase TextIOBase TextIOWrapper BufferedReader BufferedWriter SEEK_SET SEEK_CUR SEEK_END DEFAULT_BUFFER_SIZE UnsupportedOperation
codecs lookup encode decode BOM_UTF8 BOM_UTF16 BOM_UTF16_LE BOM_UTF16_BE BOM_UTF32 BOM_UTF32_LE BOM_UTF32_BE CodecInfo Codec IncrementalEncoder IncrementalDecoder BufferedIncrementalDecoder StreamReader StreamWriter getincrementaldecoder getincrementalencoder charmap_build charmap_encode charmap_decode
inspect isclass isfunction ismethod isroutine isbuiltin isgenerator isgeneratorfunction iscoroutine iscoroutinefunction isawaitable isasyncgen isasyncgenfunction isabstract cleandoc
sys version_info version maxsize maxunicode byteorder platform hexversion implementation float_info int_info hash_info flags intern getsizeof getrecursionlimit exc_info
os PathLike fspath sep altsep linesep name curdir pardir extsep pathsep devnull fsencode fsdecode urandom
os.path join split splitext basename dirname normpath normcase isabs commonprefix commonpath splitdrive sep altsep curdir pardir extsep pathsep devnull
warnings warn
"""
LIBRARY = {}
for _entry in _TABLE.replace("\n", "|").split("|"):
    if _entry.strip():
        _name, *_words = _entry.split()
        if _words[0] == "*":
            _m = importlib.import_module(_name)
            _public = getattr(_m, "__all__", None) or [k for k in vars(_m) if not k.startswith("_")]
            LIBRARY[_name] = {k for k in _public if not isinstance(getattr(_m, k, None), types.ModuleType)} - set(_words[2:])
        else:
            LIBRARY[_name] = set(_words)

BUILTINS = set("""abs aiter all anext any ascii bin bool bytearray bytes callable chr classmethod complex delattr dict dir divmod enumerate filter float format frozenset getattr hasattr hash hex id int
isinstance issubclass iter len list map max memoryview min next object oct ord pow print property range repr reversed round set setattr slice sorted staticmethod str sum super tuple type zip
None True False Ellipsis NotImplemented __name__ __doc__ __debug__ __annotations__""".split())
import builtins as _b                                                                                                # noqa: E402
BUILTINS |= {k for k, v in vars(_b).items() if isinstance(v, type) and issubclass(v, BaseException)}
REFUSED = {k for k in vars(_b)} - BUILTINS | set("__builtins__ __loader__ __spec__ __path__ __file__ __package__ __import__ __build_class__ __cached__".split())
NOT_ASSIGNED = REFUSED | {"__name__"} - {"open"}                 # a module may not rebind these for itself

# names after a dot. An ordinary name is fine, since what it leads to was put there by checked code or by the caller. These aren't:
FRAMES = set("""gi_frame gi_code gi_yieldfrom cr_frame cr_code cr_await cr_origin ag_frame ag_code ag_await tb_frame tb_next f_back f_builtins f_globals f_locals f_code f_trace
func_globals func_code func_closure obj _convert_ _create_ _evaluate""".split())              # AttributeError.obj can be a module
DUNDERS = set("""class name qualname doc module annotations slots mro bases base func wrapped cause context suppress_context traceback notes version all author init new call del repr str bytes format hash bool
eq ne lt le gt ge len length_hint iter next reversed contains getitem setitem delitem missing set_name setattr delattr enter exit aenter aexit aiter anext await index int float complex round trunc floor ceil
add radd iadd sub rsub isub mul rmul imul matmul rmatmul imatmul truediv rtruediv itruediv floordiv rfloordiv ifloordiv mod rmod imod divmod rdivmod pow rpow ipow lshift rlshift ilshift rshift rrshift irshift and rand iand or ror ior xor rxor ixor neg pos abs invert
instancecheck subclasscheck subclasshook init_subclass class_getitem origin args parameters post_init dir sizeof isabstractmethod abstractmethods members total orig_bases fspath prepare""".split())


# Left out above on purpose, since each can be talked into more than it seems to do:
#   enum.global_enum, Enum._convert_   read and write the names of any loaded module, chosen by a text
#   ForwardRef._evaluate               runs a text as code
#   copy.copy, UserDict.copy           call whatever __reduce_ex__ returns, then set attributes with chosen names on the result
#   functools.update_wrapper           hands one thing's __dict__ to an object of the caller's choosing. @wraps(f) right on a `def` can't, so that is allowed
#   weakref.finalize                   its registry lists what other code wants called when Python stops


def dotted(name):
    """Whether `x.name` is allowed for any x."""
    if name.startswith("__") and name.endswith("__") and len(name) > 4:
        return name[2:-2] in DUNDERS
    return name not in FRAMES and name not in ("format", "format_map")          # str.format can read any attribute; see plain_format


def plain_format(text):
    """Whether text.format(...) only uses whole arguments: no {0.x} and no {0[x]}."""
    import string
    try:
        todo = [text]
        while todo:
            for _, field, spec, _ in string.Formatter().parse(todo.pop()):
                if field and ("." in field or "[" in field):
                    return False
                if spec:
                    todo.append(spec)
        return True
    except ValueError:
        return False
