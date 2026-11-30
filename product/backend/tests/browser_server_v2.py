import os

from browser_server import main

if __name__ == "__main__":
    os.environ["PANTAU_BROWSER_V2"] = "1"
    main()
