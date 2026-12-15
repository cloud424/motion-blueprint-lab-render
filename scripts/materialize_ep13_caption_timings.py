"""Derive the exact sidecar timing from 12 actual segment ASS inputs."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import json
from fractions import Fraction
N=12
P=Path

def msec(t):
    h,m,s=t.split(':')
    return int(3600000*int(h)+60000*int(m)+1000*Decimal(s))

def timing(ms, ass):
    if ass:
        n=(ms+5)//10
        return f'{n//360000}:{n//6000%60:02d}:{n//100%60:02d}.{n%100:02d}'
    return f'{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}'

cues=[]
template=None
previous=0
for i in range(N):
    source=P(f'{i+1:02d}.ass').read_text()
    head=source.split('Dialogue: ',1)[0]
    assert template is None or template==head
    template=head
    offset=round(Fraction(i*347*1000,24))
    for line in source.splitlines():
        if not line.startswith('Dialogue: '):
            continue
        parts=line[len('Dialogue: '):].split(',',9)
        a,b=(msec(parts[j])+offset for j in (1,2))
        assert len(parts)==10 and parts[3]=='Main' and previous<=a<b
        assert 1<=len(parts[9].split(r'\N'))<=3 and not re.search(r'[{}]', parts[9])
        previous=b
        cues.append((a,b,parts))
assert len(cues)>=36
with P('EP13_R3_MobileSafe_English_Captions.ass').open('w',encoding='utf-8') as out:
    out.write(template)
    for a,b,p in cues:
        p[1:3]=[timing(a,True),timing(b,True)]
        out.write('Dialogue: '+','.join(p)+'\n')
with P('EP13_English_Subtitles.srt').open('w',encoding='utf-8') as out:
    for n,(a,b,p) in enumerate(cues,1):
        out.write(f'{n}\n{timing(a,False)} --> {timing(b,False)}\n'+p[9].replace(r'\N','\n')+'\n\n')
print(len(cues))
