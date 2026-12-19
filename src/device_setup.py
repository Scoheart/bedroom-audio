"""First-run receiver selection, also available in the frozen application."""
from __future__ import annotations
from datetime import datetime
import shutil
import common


def selection_config(first, second, preferred=''):
    """Persist only explicit selection; discovery metadata stays on this PC."""
    import re
    selected = []
    for record in (first, second):
        raw = record.get('id') if isinstance(record, dict) else None
        if not isinstance(raw, str) or not re.fullmatch(r'(?:[0-9a-fA-F]{12}|(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})', raw):
            raise ValueError('请选择有效的 HomePod。')
        identity = common.normalize(raw)
        selected.append({'id': identity, 'name': str(record.get('name', '')).strip() or 'HomePod'})
    if selected[0]['id'] == selected[1]['id']:
        raise ValueError('请分别选择两台不同的音箱。')
    a, b = first.get('pair_id'), second.get('pair_id')
    if a and b and a != b:
        raise ValueError('这两台音箱属于不同立体声组，请先在「家庭」App 中确认配对。')
    preferred = common.normalize(preferred)
    if preferred and preferred not in {d['id'] for d in selected}:
        preferred = ''
    return {'devices': selected, 'preferred_receiver': preferred}


def save_selection(folder, first, second, preferred=''):
    config = selection_config(first, second, preferred)
    path = folder/'config.json'
    if path.exists():
        backup = folder/('config.backup.' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
        shutil.copy2(path, backup)
    common.write_json(path, config)
    return config
