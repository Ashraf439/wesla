# WESLA's code runner: Rscript has no console, so readline() would not wait for input.
# This reads a line from the program's input instead, so the user can type it while the program runs.
readline <- function(prompt = "") {
  cat(prompt); flush(stdout())
  if (!exists(".wesla_stdin", envir = globalenv())) {
    con <- file("stdin"); open(con); assign(".wesla_stdin", con, envir = globalenv())
  }
  line <- readLines(get(".wesla_stdin", envir = globalenv()), n = 1)
  if (length(line) == 0) "" else line
}
