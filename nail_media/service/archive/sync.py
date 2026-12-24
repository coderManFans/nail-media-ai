import argparse
from nail_media.service.archive.archive import stage_catalog
from nail_media.service.archive.guard import (
    ALLOWED_REMOTES, ARCHIVE_BRANCH, git as _git, require_confirmation, verify_checkout)

def sync(db, checkout, *, confirmed=False, allowed_remotes=ALLOWED_REMOTES):
    require_confirmation(confirmed)
    # 分支与工作区 cleanliness 必须在写 media.jsonl 之前判定，否则会把自己写脏
    root = verify_checkout(checkout, allowed_remotes=allowed_remotes, branch=ARCHIVE_BRANCH,
                           require_clean=True)
    def git(*args):
        return _git(root, *args)
    git("pull","--ff-only","origin",ARCHIVE_BRANCH)
    count = stage_catalog(db,root,allowed_remotes=allowed_remotes)
    git("add","--","catalog/media.jsonl")
    if git("diff","--cached","--name-only"):
        git("commit","-m","Update authorized media catalog","--","catalog/media.jsonl")
    git("push","origin","HEAD:main")
    return count

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db",default="runtime/catalog.sqlite3")
    p.add_argument("--checkout",required=True)
    p.add_argument("--confirm-authorized-private",action="store_true")
    a = p.parse_args()
    print(sync(a.db,a.checkout,confirmed=a.confirm_authorized_private))

if __name__ == "__main__":
    main()
