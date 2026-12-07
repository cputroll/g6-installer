"""Read native runtime settings on entry; patch only explicitly selected keys on save."""
import codecs
import math
import os
from pathlib import Path
import re
import tempfile

from runtime_options import ALIASES, CLASSIC, options


def safe(path):
    if path != path.resolve():
        raise ValueError('Unsafe runtime configuration path.')
    return path


class Ini:
    def __init__(self, path):
        self.path = safe(path)
        try:
            if path.stat().st_size > 2**20: raise ValueError(f'{path.name} exceeds 1 MiB; left unchanged.')
            raw = path.read_bytes()
        except FileNotFoundError:
            raw = b''
        self.bom, self.encoding = next(((bom, enc) for bom, enc in (
            (codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'),
            (codecs.BOM_UTF16_BE, 'utf-16-be')) if raw.startswith(bom)), (b'', 'utf-8'))
        self.lines = raw[len(self.bom):].decode(self.encoding).splitlines(keepends=True)
        self.eol = '\r\n' if any(s.endswith('\r\n') for s in self.lines) else '\n'

    def entries(self, section, key):
        current = ''
        for i, line in enumerate(self.lines):
            head = re.match(r'^\s*\[([^]]+)\]',line)
            if head:
                current = head[1].strip().lower()
                continue
            if current != section: continue
            match = re.match(r'^([ \t]*([^=;#\s]+)[ \t]*=[ \t]*)([^;#\r\n]*?)([ \t]*(?:[;#][^\r\n]*)?)(\r?\n)?$',line)
            if match and match[2].lower() == key.lower(): yield i, match

    def get(self, section, key, fallback=None):
        if key=='game_dir' and not section:
            # CNF's one free-form option: ; and # are legal path characters.
            return next((line.partition('=')[2].strip().strip('"') for line in reversed(self.lines)
                         if re.match(r'^\s*game_dir\s*=',line,re.I)),fallback)
        return next((m[3].strip() for _,m in reversed(list(self.entries(section,key)))), fallback)

    def change(self, section, key, value):
        hits = list(self.entries(section,key))
        if value is None:
            for i,_ in reversed(hits): self.lines.pop(i)
        elif hits:
            i,m = hits[-1]
            self.lines[i] = m[1] + value + m[4] + (m[5] or '')
        else:
            pos, active, found = len(self.lines), not section, not section
            for i,line in enumerate(self.lines):
                h = re.match(r'^\s*\[([^]]+)\]',line)
                if h:
                    if active: pos = i; break
                    active = h[1].strip().lower() == section
                    found |= active
            insert = ([] if found else [f'[{section}]{self.eol}']) + [f'{key} = {value}{self.eol}']
            if pos and not self.lines[pos-1].endswith('\n'): insert.insert(0,self.eol)
            self.lines[pos:pos] = insert

    def save(self):
        safe(self.path).parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as out:
            tmp = Path(out.name)
            try: out.write(self.bom + ''.join(self.lines).encode(self.encoding))
            except BaseException:
                out.close(); tmp.unlink(missing_ok=True); raise
        try: os.replace(tmp, self.path)
        finally: tmp.unlink(missing_ok=True)


def validated(o, value):
    if not isinstance(value,str) or len(value)>1024 or any(ord(ch)<32 for ch in value):
        raise ValueError('Use a single line of text.')
    value = value.strip()
    if o.values:
        if value not in o.values: raise ValueError(f'Unsupported {o.label.lower()} value.')
    elif value == 'default' and o.default == 'default': pass
    elif o.kind in ('float','positive') or o.kind.startswith(('int:', 'float:')):
        parts = o.kind.split(':')
        try: n = int(value) if parts[0] == 'int' else float(value)
        except ValueError: raise ValueError('Enter a number.') from None
        if (not math.isfinite(n) or (o.kind == 'positive' and n <= 0) or
                (len(parts)==3 and not float(parts[1]) <= n <= float(parts[2]))):
            raise ValueError('Enter a value from '+parts[1]+' to '+parts[2]+'.' if len(parts)==3 else 'Enter a valid finite number.')
    elif o.kind == 'color':
        if not re.fullmatch(r'#[0-9A-Fa-f]{6}|red|amber|magenta|white|off',value): raise ValueError('Use a named color, #RRGGBB or off.')
    elif o.kind == 'folder':
        if not Path(value).is_absolute() or any(x in value for x in ';#'): raise ValueError('Enter an absolute folder path without ; or #.')
    elif o.kind == 'binding':
        if not re.fullmatch(r'[A-Za-z0-9_+\-]+(?:\s*,\s*[A-Za-z0-9_+\-]+)*',value): raise ValueError('Enter key names separated by commas.')
    elif o.kind == 'name':
        if not re.fullmatch(r'[\w -][\w. -]{0,127}',value): raise ValueError('Enter a file name without a path.')
    else: raise ValueError('Read-only option.')
    return value


class Settings:
    def __init__(self, root, name, config):
        self.root, self.name, self.config = safe(root), name, config
        self.rows = options(name)
        self.data = root / 'data/7952987A'
        self.documents = {}

    def doc(self, store):
        paths = {'menu': self.data/'menu_style.ini','picture':self.data/'settings.ini',
                 'layer':self.data/'settings.ini','options':self.root/'options.ini','bindings':self.root/'bindings.ini'}
        if store == 'controls':
            candidates = [self.root/'controls.ini',self.data/'controls.ini',self.root/'bin/controls.ini']
            path = next((f for f in candidates if f.exists()),candidates[0])
        else: path = paths[store]
        if path not in self.documents: self.documents[path] = Ini(path)
        return self.documents[path]

    def value(self,o):
        if o.store in ('env','launcher'):
            return self.config.get('runtime_options',{}).get(self.name,{}).get(o.key,o.default)
        if o.store=='info': return o.default
        if o.store=='preset': return 'performance' if self.doc('menu').get('','performance_preset_backup')=='1' else 'restore'
        section = o.store if o.store in ('picture','layer') else ''
        doc = self.doc(o.store)
        v = doc.get(section,o.key)
        if v is None and o.store=='controls':
            for alias in ALIASES.get(o.key,'').split():
                v = doc.get('',alias)
                if v is not None: break
            if o.key=='profile' and any(doc.get('',k) is not None for k in (*CLASSIC,*' '.join(ALIASES.values()).split())):
                return 'custom'
        if v is None and self.name=='larp' and o.key=='frame_rate': v=self.doc('options').get('','frame_rate')
        if self.name=='larp' and o.key=='stream_budget' and v in (None,'default'):
            v=self.doc('menu').get('','stream_budget')
        return v or o.default

    def write(self,o,value):
        value = validated(o,value)
        self.documents.clear()  # Merge any external edits since the group opened.
        if o.store in ('env','launcher'):
            saved = self.config.setdefault('runtime_options',{}).setdefault(self.name,{})
            if value==o.default: saved.pop(o.key,None)
            else: saved[o.key]=value
            return True  # Caller persists launcher.json, no runtime file touched.
        if o.store=='preset':
            pic,menu = self.doc('picture'),self.doc('menu')
            marker = 'performance_preset_backup'
            active = menu.get('',marker)=='1'
            if (value=='performance') == active: return False
            for k,new in [('upscaler_mode','ultra performance'),('texture_detail','2 levels down')]:
                back = marker+'_'+k
                if active:
                    prior = menu.get('',back)
                    if prior is not None: pic.change('picture',k,prior)
                    menu.change('',back,None)
                else:
                    menu.change('',back,pic.get('picture',k,'default')); pic.change('picture',k,new)
            menu.change('',marker,None if active else '1')
            if active: pic.save(); menu.save()
            else: menu.save(); pic.save()
            return False
        doc = self.doc(o.store)
        if o.store=='controls' and o.key=='profile' and value!='custom':
            for k in [*CLASSIC,*' '.join(ALIASES.values()).split()]:
                doc.change('',k,CLASSIC.get(k) if value=='classic' else None)
        if o.store=='controls' and o.kind=='binding':
            doc.change('','profile','custom')
            for alias in ALIASES.get(o.key,'').split(): doc.change('',alias,None)
        if self.name=='larp' and o.key=='stream_budget' and value=='default':
            menu = self.doc('menu')
            if menu.get('','stream_budget') is not None: menu.change('','stream_budget',None); menu.save()
        doc.change(o.store if o.store in ('picture','layer') else '',o.key,None if value=='Built-in' else value)
        doc.save()
        return False
