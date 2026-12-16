import re, json, hashlib
from pathlib import Path
from datetime import date
from docx import Document

MONTHS={'Jan':1,'Feb':2,'Mar':3,'Apr':4,'May':5,'Jun':6,'Jul':7,'Aug':8,'Sep':9,'Oct':10,'Nov':11,'Dec':12}

def dates(text):
    iso=re.findall(r'202[67]-\d{2}-\d{2}',text)
    if iso:return sorted(set(iso))
    out=[]
    for part in text.split(';'):
        m=re.search(r'\b('+'|'.join(MONTHS)+r')\.?\s+(.*)',part)
        if m:
            for n in re.findall(r'\b\d{1,2}\b',m[2]):
                out.append(date(2027,MONTHS[m[1]],int(n)).isoformat())
    return sorted(set(out))

def ingest(root):
    records=[]
    for p in sorted((root/'knowledge').rglob('*.docx')):
        if p.name.startswith('~$'):continue
        d=Document(p)
        text='\n'.join([x.text for x in d.paragraphs]+[' | '.join(c.text for c in r.cells) for t in d.tables for r in t.rows])
        lines=text.splitlines(); code=p.name.split('_')[0]; term=p.parent.name
        title=lines[0].split(' - ',1)[-1]
        credit=re.search(r'(\d+)\s*credits',text,re.I)
        credits=int(credit[1]) if credit else (2 if re.search(r'two.credit',text,re.I) else None)
        teacher=re.search(r'(?m)^Instructor:\s*(.+)',text)
        c={'code':code,
           'title':title,
           'term':term,
           'kind':'Required' if '| Required' in text else 'Elective',
           'credits':credits,
           'credit_origin':'source' if credits else 'unknown','teacher':teacher[1] if teacher else 'To be announced',
           'source':str(p.relative_to(root)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),
           'text':text,
           'sections':{},
           'prerequisites':[],
           'exclusions':[],
           'paired':None,
           'approval_required':'reviewing CVs' in text,
           'issues':[]}
        if 'requires ISOM5510' in text or 'Prerequisite: ISOM5510' in text:c['prerequisites']=['ISOM5510']
        if 'Prerequisite: MGMT5984' in text:c['prerequisites']=['MGMT5984']
        if code in ('MGMT5984','MGMT5985'):c['paired']='MGMT5985' if code=='MGMT5984' else 'MGMT5984'
        
        for match in re.finditer(r'(?:Exclusion[s]?:|Exclusions are)\s*([^\.\n]+)',text,re.I):c['exclusions']+=re.findall(r'[A-Z]{4}\d{4}[A-Z]?',match[1])
        start=text.find('Class meets at'); end=text.find('REFERENCE BOOK',start)
        schedule=text[start:end] if start>=0 else ''
        pattern=r'(?m)^(?:'+code+r'\s+)?(L\d)([^\n]*?):[^\n]*?(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})([^\n]*)\nClass dates:\s*([^\n]*(?:\n(?:202[67]-|\d{4}-)[^\n]*)*)'
        
        for m in re.finditer(pattern,schedule):
            sec,detail,a,b,loc,ds=m.groups()
            status='simulated' if 'simulated' in detail or 'simulation syllabus' in text else ('published in supplied document' if 'published' in detail else 'source; not independently verified')
            room=loc.strip(' ,'); room=re.sub(r'^\s*(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s*','',room)
            if 'MScLH' in room:room=room.replace('MScLH','MSc Learning Hub')
            for day in dates(ds):c['sections'].setdefault(sec,[]).append({'date':day,'start':a,'end':b,'location':room,'type':'Exam' if 'exam' in detail.lower() else 'Class','status':status})
        
        for m in re.finditer(r'Final exam for all sections:\s*(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})[^\n]*?((?:Jan|Feb|Mar)\.?\s*\d{1,2})',schedule):
            for ev in c['sections'].values():
                for day in dates(m[3]):ev.append({'date':day,'start':m[1],'end':m[2],'location':'Exam venue TBC','type':'Exam','status':'source; not independently verified'})
        if not c['sections']:c['issues'].append('No usable schedule was parsed.')
        if credits is None:c['issues'].append('Credits are not stated.')
        c['assessments']=[x for x in lines if ' | ' in x and '%' in x]
        records.append(c)
    return records

def load_catalog(root):
    root=Path(root); data=root/'data';data.mkdir(exist_ok=True)
    courses=ingest(root)
    (data/'courses.json').write_text(json.dumps(courses,indent=2))
    return courses
