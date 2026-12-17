# WESLA code runner: show output at once, so a prompt shows before the program waits for input.
package wesla_unbuffer;
select((select(STDOUT), $| = 1)[0]);
1;
