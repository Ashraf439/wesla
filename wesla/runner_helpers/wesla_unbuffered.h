/* WESLA code runner: no output buffering, so a prompt shows before the program waits for input. */
#include <stdio.h>
__attribute__((constructor)) static void wesla_unbuffered(void) { setvbuf(stdout, NULL, _IONBF, 0); }
