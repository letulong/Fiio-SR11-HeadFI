import os
for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")
