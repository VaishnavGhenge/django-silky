"""Editors that source links can open, and which of them this computer has.

A web page cannot see installed apps. The server can, and in development it usually
runs on the same computer as the browser, so it looks for the reader.
"""
import os
import shutil
from ipaddress import ip_address

# `{path}` keeps its slashes, `{file}` is encoded as one query value.
EDITORS = [
    {'key': 'vscode', 'name': 'VS Code', 'url': 'vscode://file{path}:{line}',
     'apps': ['Visual Studio Code'], 'commands': ['code']},
    {'key': 'cursor', 'name': 'Cursor', 'url': 'cursor://file{path}:{line}',
     'apps': ['Cursor'], 'commands': ['cursor']},
    {'key': 'zed', 'name': 'Zed', 'url': 'zed://file{path}:{line}',
     'apps': ['Zed'], 'commands': ['zed', 'zeditor']},
    {'key': 'windsurf', 'name': 'Windsurf', 'url': 'windsurf://file{path}:{line}',
     'apps': ['Windsurf'], 'commands': ['windsurf']},
    {'key': 'pycharm', 'name': 'PyCharm', 'url': 'pycharm://open?file={file}&line={line}',
     'apps': ['PyCharm', 'PyCharm CE', 'PyCharm Community Edition', 'PyCharm Professional Edition'],
     'commands': ['pycharm', 'pycharm-community', 'pycharm-professional', 'charm']},
    {'key': 'sublime', 'name': 'Sublime Text', 'url': 'subl://open?url=file://{file}&line={line}',
     'apps': ['Sublime Text'], 'commands': ['subl']},
]
APP_FOLDERS = ['/Applications', '~/Applications']


def is_same_computer(request):
    """True for a direct request from this machine; a proxy in front hides where the reader is."""
    if request is None or request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('HTTP_FORWARDED'):
        return False
    try:
        return ip_address(request.META.get('REMOTE_ADDR') or '').is_loopback
    except ValueError:
        return False


def _is_installed(editor):
    return (any(os.path.isdir(os.path.join(os.path.expanduser(folder), app + '.app'))
                for folder in APP_FOLDERS for app in editor['apps'])
            or any(shutil.which(command) for command in editor['commands']))


def editors_for(request):
    """Every editor with its link format, the ones found on the reader's computer first."""
    look = is_same_computer(request)
    found = [{'key': e['key'], 'name': e['name'], 'url': e['url'], 'installed': look and _is_installed(e)} for e in EDITORS]
    return sorted(found, key=lambda e: not e['installed'])
