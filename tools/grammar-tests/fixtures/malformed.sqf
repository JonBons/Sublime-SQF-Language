// Deliberately malformed input: the grammar must never throw while tokenizing.
private _unclosedBlock = {
private _unclosedArray = [1, 2, 3
private _unclosedParen = (1 + 2
private _unclosedString = "oops
private _unclosedSingle = 'oops
/* unclosed block comment
? ~ @ $ % & |
#define NO_VALUE
#unknown_directive foo
private _numbers = 0x 1. 1e 1e+ 123abc