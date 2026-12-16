from collections import defaultdict
from datetime import date
from typing import List,Optional,Literal
from pydantic import BaseModel,Field,ConfigDict,model_validator

class ScheduleRule(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind:Literal['max_courses_per_day','max_days_per_week','consecutive_days','max_gap_minutes']
    strength:Literal['hard','prefer']='hard'
    limit:Optional[int]=Field(default=None,ge=0,le=1440)
    terms:List[Literal['Fall_1','Fall_2','Spring_1','Spring_2']]=Field(default_factory=list)
    days:List[int]=Field(default_factory=lambda:list(range(7)))
    include_exams:bool=False
    source_text:str=''

    @model_validator(mode='after')
    def valid_rule(self):
        if not self.days or any(type(d) is not int or d not in range(7) for d in self.days):raise ValueError('Schedule-rule days must use Monday0..Sunday6.')
        if self.kind in ('max_courses_per_day','max_days_per_week'):
            if self.limit is None and (self.strength=='hard' or self.kind=='max_courses_per_day'):raise ValueError('A course/day limit needs the stated number.')
            if self.limit is not None and not 1<=self.limit<=(7 if self.kind=='max_days_per_week' else 100):raise ValueError('Invalid course/day limit.')
        if self.kind=='consecutive_days' and self.limit is not None and not 1<=self.limit<=7:raise ValueError('Consecutive days must be1..7.')
        if self.kind=='max_gap_minutes' and self.strength=='hard' and self.limit is None:raise ValueError('A hard maximum gap needs an explicit duration; ask for clarification.')
        return self


def minute(clock):
    h,m=clock.split(':');return int(h)*60+int(m)
def entries(courses,rule,selected=None,keys=None):
    out=[];seen=set()
    for c in courses:
        if rule.terms and c['term'] not in rule.terms:continue
        for sec,events in c['sections'].items():
            key=(c['code'],sec)
            if keys is not None and key not in keys:continue
            if selected is not None and selected.get(c['code'])!=sec:continue
            for e in events:
                day=date.fromisoformat(e['date'])
                if day.weekday() not in rule.days or (not rule.include_exams and e.get('type','Class')!='Class'):continue
                item=(key,e['date'],minute(e['start']),minute(e['end']))
                if item not in seen:out.append(item);seen.add(item)
    grouped=defaultdict(list)
    for key,day,a,b in out:grouped[(key,day)].append((a,b))
    merged=[]
    for (key,day),intervals in grouped.items():
        spans=[]
        for a,b in sorted(intervals):
            if spans and a<=spans[-1][1]:spans[-1]=(spans[-1][0],max(b,spans[-1][1]))
            else:spans.append((a,b))
        merged.extend((key,day,a,b) for a,b in spans)
    return merged

def by_date(items):
    out=defaultdict(list)
    for key,day,a,b in items:out[day].append((key,a,b))
    return out

def by_week(days):
    out=defaultdict(list)
    for d in days:
        year,week,_=date.fromisoformat(d).isocalendar();out[(year,week)].append(d)
    return out

def rule_bound(items,rule):
    days=by_date(items)
    if rule.kind=='max_courses_per_day':return max(1,sum(len({key[0] for key,_,_ in ev}) for ev in days.values()))
    if rule.kind=='max_days_per_week':return max(1,7*len(by_week(days)))
    if rule.kind=='consecutive_days':return max(1,14*len(by_week(days)))
    return max(1,1440*len(days))

def summary(rule):
    if rule.kind=='max_courses_per_day':text=f'At most {rule.limit} different course(s) per date'
    elif rule.kind=='max_days_per_week':text=f'At most {rule.limit} teaching day(s) per week' if rule.limit is not None else 'Minimize teaching days per week'
    elif rule.kind=='consecutive_days':text='Consecutive teaching days each week'+(f', at most {rule.limit} days' if rule.limit is not None else '')
    else:text=f'At most {rule.limit} minutes between adjacent courses' if rule.limit is not None else 'Minimize gaps between adjacent courses'
    return text+(' (preference)' if rule.strength=='prefer' else ' (required unless explicitly relaxed)')+('; terms: '+', '.join(rule.terms) if rule.terms else '')+('; includes exams' if rule.include_exams else '; classes only')

def evaluate_rule(selected,courses,rule):
    daily=by_date(entries(courses,rule,selected=selected));cost=0;notes=[]
    if rule.kind=='max_courses_per_day':
        for d,ev in sorted(daily.items()):
            codes=sorted({key[0] for key,_,_ in ev});over=max(0,len(codes)-rule.limit);cost+=over
            if over:notes.append(f'{d}: {len(codes)} different courses ({", ".join(codes)}), above your daily limit of {rule.limit}.')
    elif rule.kind in ('max_days_per_week','consecutive_days'):
        for (year,week),days in sorted(by_week(daily).items()):
            weekdays=sorted({date.fromisoformat(d).weekday() for d in days});count=len(weekdays)
            over=max(0,count-rule.limit) if rule.limit is not None else 0
            if rule.kind=='max_days_per_week':
                cost+=over if rule.limit is not None else count
                if over:notes.append(f'{year}-W{week:02}: {count} teaching days, above your weekly limit of {rule.limit}.')
            else:
                holes=weekdays[-1]-weekdays[0]+1-count;cost+=holes+over
                if holes:notes.append(f'{year}-W{week:02}: teaching days are not consecutive ({holes} empty day(s) between them).')
                if over:notes.append(f'{year}-W{week:02}: {count} teaching days exceed your consecutive-day limit of {rule.limit}.')
    else:
        for d,ev in sorted(daily.items()):
            ordered=sorted(ev,key=lambda x:(x[1],x[2],x[0]))
            for (ka,a,b),(kb,c,end) in zip(ordered,ordered[1:]):
                if ka[0]==kb[0] or c<b:continue
                gap=c-b;over=max(0,gap-(rule.limit or 0));cost+=over
                if over and rule.limit is not None:notes.append(f'{d}: {gap}-minute gap between {ka[0]} and {kb[0]}, above your {rule.limit}-minute limit.')
    return cost,notes

def violations(selected,courses,p,hard_only=False):
    out=[]
    for rule in p.schedule_rules:
        if hard_only and rule.strength!='hard':continue
        _,notes=evaluate_rule(selected,courses,rule)
        out.extend({'dimension':'time','course':'','rule':rule.kind,'message':note} for note in notes)
    return out

def normalized_cost(selected,courses,p):
    return sum(evaluate_rule(selected,courses,r)[0]/rule_bound(entries(courses,r),r) for r in p.schedule_rules)
