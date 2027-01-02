//! Helpers of latex-build.sh. See scripts/README.md.
mod compare;
mod deps;
mod inventory;
mod key;
mod preamble;
mod preview;
mod scope;
mod state;
mod util;

const USAGE: &str = "usage: latex-tools.sh COMMAND ...
  inventory [--json] [root]                     list the documents of the repository
  preview [--force] [--open] section.tex        typeset only the section of a file
  compare [--warm-runs N] [--dpi N] main.tex    check cached builds against ordinary ones
Used by latex-build.sh: key, state, preamble, deps, scope, figures";

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let rest: Vec<&str> = args.iter().skip(1).map(String::as_str).collect();
    let status = match args.first().map(String::as_str) {
        Some("key") => key::main(&rest),
        Some("state") => state::main(&rest),
        Some("deps") => deps::main(&rest),
        Some("preamble") => preamble::main(&rest),
        Some("scope") => scope::main(&rest),
        Some("figures") => scope::figures(&rest),
        Some("inventory") => inventory::main(&rest),
        Some("preview") => preview::main(&rest),
        Some("compare") => compare::main(&rest),
        _ => {
            eprintln!("{USAGE}");
            2
        }
    };
    std::process::exit(status);
}
