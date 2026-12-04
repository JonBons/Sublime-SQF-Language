// Preprocessor directives
#define MY_MACRO 1
#define MY_FUNCTION(x) (x + 1)
#define MULTI_LINE(x) \
    (x + 1)
#undef MY_MACRO
#include "path\to\file.hpp"
#include <path/file.hpp>
#ifdef MY_MACRO
#else
#endif
#if MY_MACRO
#elseif 1
#endif
#pragma hemtt suppress { pw3_padded_arg }
private _value = __FILE__;
private _line = __LINE__;
private _debug = __A3_DEBUG__;