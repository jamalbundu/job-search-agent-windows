import shutil
import sys


def main():
    found = shutil.which("claude")
    if not found:
        sys.exit("claude was not found on PATH. Install Claude Code, then open a new terminal.")
    print(found)


if __name__ == "__main__":
    main()
