from preferences import DIMENSIONS
from schedule_rules import violations as calendar_violations,normalized_cost,summary as rule_summary
from datetime import date
from itertools import combinations
import time

def score_terms(matches,p,priority_order=(),required=False):
    tiers=[[d] for d in priority_order] if priority_order else p.priority_tiers
    return tuple(-matches[d] for tier in tiers for d in tier if not required or d in ('time','location'))


TERMS=['Fall_1','Fall_2','Spring_1','Spring_2']
DEFAULT_CAPS={'Fall_1':8,'Fall_2':8,'Spring_1':8,'Spring_2':6}
MIN_CREDITS={'Fall_1':2,'Fall_2':4,'Spring_1':4,'Spring_2':2}

def term_label(term):return term.replace('_',' ')
def before(a,b):return TERMS.index(a)<TERMS.index(b)
def planning_context(courses,completed,p=None):
    done=set(completed);ended={c['term'] for c in courses if c['code'] in done}
    offered={c['term'] for c in courses}
    terms=[t for t in TERMS if t in offered and t not in ended]
    earned=sum(credit(c) for c in courses if c['code'] in done)
    caps={t:(8 if t=='Fall_1' else (p.term_caps.get(t,DEFAULT_CAPS[t]) if p else DEFAULT_CAPS[t])) for t in terms}
    return {'terms':terms,'completed_terms':[t for t in TERMS if t in ended],'completed_credits':earned,'target':max(0,30-earned),'caps':caps,'minimums':{t:MIN_CREDITS[t] for t in terms}}
def preferred_campuses(p):return list(dict.fromkeys(p.locations or ([p.location] if p.location else [])))
def campus_mismatch(event,p):
    place=campus(event);preferred=preferred_campuses(p)
    return place in p.excluded_locations or bool(preferred and place not in preferred)

def session_scores(c,events,p,relevance,*,time_cost=None,location_cost=None):
    requested=list(dict.fromkeys(p.must+p.course_order));code=c['code']
    course=(1000 if code in p.must else int(900*(len(requested)-requested.index(code))/len(requested)) if code in requested else 0)
    if code in p.exclude:course=-1000
    conditions=max(1,len(p.blocked_days)+len(p.avoid_days)+len(p.blocked_windows)+int(p.earliest>0)+int(p.latest<1440)+int(p.avoid_morning)+int(p.prefer_evening)+int(p.prefer_afternoon)+int(bool(p.preferred_windows)))
    if time_cost is None:time_cost=time_preference_cost(events,p,c['term'])
    time=-round(1000*time_cost/(max(1,len(events))*conditions))
    classes=[e for e in events if e.get('type','Class')=='Class']
    if location_cost is None:
        location_cost=sum(campus_mismatch(e,p) for e in classes) if preferred_campuses(p) or p.excluded_locations else 0
    location=-round(1000*location_cost/max(1,len(classes)))
    return {'courses':course,'career':round(1000*relevance.get(code,0)),'time':time,'location':location}

def minutes(t):a,b=t.split(':');return int(a)*60+int(b)
def campus(e):
    s=e['location'].lower()
    if 'business school central' in s:return 'Admiralty'
    if 'millennity' in s:return 'Millennity'
    if 'learning hub' in s or 'kwun tong' in s:return 'Millennity'
    if 'lsk' in s or 'clear water bay' in s:return 'Clear Water Bay'
    if 'admiralty' in s or 'golden bell' in s:return 'Admiralty'
    if ' '.join(s.split())=='room tbc' and e.get('type','Class')!='Exam':return 'Admiralty'
    return 'Unknown'

def credit(course):
    return course['credits'] or 0

def conflict(a,b):return any(x['date']==y['date'] and minutes(x['start'])<minutes(y['end']) and minutes(y['start'])<minutes(x['end']) for x in a for y in b)

def internship_clash(events,p):
    rule=getattr(p,'internship',None)
    if not rule:return False
    return any(date.fromisoformat(e['date']).weekday() in p.reserved_days
        and minutes(e['start'])<rule.end and rule.start<minutes(e['end']) for e in events)


def assessment_violations(codes,lookup,p):
    errors=[]
    for attr,word in [('max_finals','exam'),('max_presentations','presentation')]:
        limit=getattr(p,attr,None)
        count=sum(any(word in a.lower() for a in lookup[code]['assessments']) for code in codes)
        if limit is not None and count>limit:errors.append(f'The plan contains {count} courses with {word} assessments; maximum is {limit}.')
    return errors


def calendar_errors(selected,courses,lookup,p):
    days={date.fromisoformat(e['date']).weekday() for code,sec in selected.items() for e in lookup[code]['sections'][sec]}
    errors=[]
    if p.max_days is not None and len(days)>p.max_days:errors.append(f'The plan uses {len(days)} weekdays; maximum is {p.max_days}.')
    if p.consecutive_days and days and max(days)-min(days)+1>p.consecutive_days:errors.append(f'Teaching days do not fit within {p.consecutive_days} consecutive weekdays.')
    return errors+[x['message'] for x in calendar_violations(selected,courses,p,hard_only=True)]


def validate(selected,courses,completed,p,target=None,strict_dimensions=()):
    lookup={c['code']:c for c in courses};errors=[];codes=list(selected)
    context=planning_context(courses,completed,p)
    target=context['target'] if target is None else target
    if any(code not in lookup for code in codes):return ['Unknown course selected.']
    if any(sec not in lookup[code]['sections'] or not lookup[code]['sections'][sec] for code,sec in selected.items()):return ['Unknown or empty course section selected.']
    if sum(credit(lookup[c]) for c in codes)!=target:errors.append(f'Planned credits must equal the remaining annual requirement of {target}.')
    for c in courses:
        if c['term'] in context['terms'] and c.get('kind')=='Required' and c['code'] not in selected:errors.append(c['code']+': required course missing.')
    if set(codes)&set(completed):errors.append('A completed course was selected again.')
    for code,sec in selected.items():
        c=lookup[code];events=c['sections'].get(sec,[])
        if internship_clash(events,p):errors.append(code+': overlaps reserved internship time.')
        if c['term'] not in context['terms'] or not events:errors.append(code+': unavailable schedule.')
        for dep in c['prerequisites']:
            if dep not in completed and not (dep in selected and before(lookup[dep]['term'],c['term'])):errors.append(code+': missing prerequisite '+dep)
        if c['paired'] and c['paired'] not in completed and c['paired'] not in selected:errors.append(code+': missing paired course.')
        if set(c['exclusions'])&(set(codes)|set(completed)) or any(code in lookup[x]['exclusions'] for x in completed if x in lookup):errors.append(code+': exclusion conflict.')
    for a,b in combinations(codes,2):
        if conflict(lookup[a]['sections'][selected[a]],lookup[b]['sections'][selected[b]]):errors.append(a+' overlaps '+b)
    for term in context['terms']:
        total=sum(credit(lookup[c]) for c in codes if lookup[c]['term']==term)
        cap=context['caps'][term]
        if cap and total>cap:errors.append(term_label(term)+': credit cap exceeded.')
        if total<context['minimums'][term]:errors.append(term_label(term)+f': at least {context["minimums"][term]} credits required.')
        if cap and cap<context['minimums'][term]:errors.append(term_label(term)+': cap is below the term minimum.')
    strict=set(strict_dimensions)
    if set(p.must)-set(completed)-set(codes):errors.append('Mandatory requested courses missing.')
    if set(codes)&set(p.exclude):errors.append('Excluded course selected.')
    errors.extend(assessment_violations(codes,lookup,p))
    if 'courses' in strict:
        if (set(p.must+p.course_order)-set(completed)-set(p.exclude))-set(codes):errors.append('Requested courses missing.')
        if set(codes)&set(p.exclude):errors.append('Excluded course selected.')
    for code,sec in selected.items():
        events=lookup[code]['sections'][sec]
        if any(event_issues(e,p,False,lookup[code]['term']) for e in events):errors.append(code+': hard time or location restriction violated.')
        if 'time' in strict and time_preference_cost(events,p,lookup[code]['term']):errors.append(code+': time preference violated.')
        if 'location' in strict and any(campus_mismatch(e,p) for e in events if e.get('type','Class')=='Class'):errors.append(code+': campus preference violated.')
    errors.extend(x['message'] for x in calendar_violations(selected,courses,p,hard_only=True))
    if 'time' in strict:errors.extend(calendar_errors(selected,courses,lookup,p))
    return errors

#the function checks hard rules as it builds each candidate and keeps the best found.
def solve(courses,completed,p,relevance,locked=None,banned=None,alternatives=3,strict_dimensions=(),feasibility_only=False,locked_sessions=None,career_floor=None,objective='balanced',priority_order=(),calendar_floor=None,enumerate_term=None):
    lookup={c['code']:c for c in courses}
    context=planning_context(courses,completed,p)
    if not context['terms']:
        msg='Target is already met. No unfinished terms remain.' if not context['target'] else f'No unfinished terms remain, but {context["target"]} annual credits are still missing. Check the completed course record.'
        return [],[msg]
    target=context['target']
    if target==0:return [],['The 30 credit target is already met. No additional course selection is needed.']

    done=set(completed);
    banned=set(banned or ());
    locked=set(locked or ())-done
    locked_sessions=locked_sessions or {}; strict=set(strict_dimensions)
    banned.update(p.exclude)
    locked.update(set(p.must)-done)
    codes=[c['code'] for c in courses if c['term'] in context['terms']]
    domains={}
    for code in codes:
        c=lookup[code]; choices=[]
        if code not in done and code not in banned and credit(c):
            for section,events in c['sections'].items():
                if not events:continue
                if internship_clash(events,p) or any(event_issues(e,p,False,c['term']) for e in events):continue
                if code in locked_sessions and section!=locked_sessions[code]:continue
                if 'time' in strict and time_preference_cost(events,p,c['term']):continue
                if 'location' in strict and any(campus_mismatch(e,p) for e in events if e.get('type','Class')=='Class'):continue
                choices.append(section)
        if code in locked_sessions and not choices:return [],['Requested session is unavailable: '+code+' '+locked_sessions[code]]
        if code in locked and not choices:return [],['Requested mandatory course is unavailable: '+code]
        domains[code]=choices

    required={c['code'] for c in courses if c['term'] in context['terms'] and c.get('kind')=='Required'}|locked
    if required-set(codes):return [],['Requested mandatory courses are unavailable: '+', '.join(sorted(required-set(codes)))]
    if 'courses' in strict:
        requested=(set(p.must)|set(p.course_order))-done-set(p.exclude)
        missing=requested-set(codes)
        if missing:return [],['Requested courses are unavailable: '+', '.join(sorted(missing))]
        required|=requested
    for code in locked_sessions:
        if code not in domains:return [],['Requested session is unavailable: '+code+' '+locked_sessions[code]]
        required.add(code)
    for code in required:
        if not domains.get(code):return [],['No available session for required course '+code+'.']

    #try the most constrained and academically dependent courses.
    def domain_size(code):
        c=lookup[code]
        links=sum(1 for x in codes if code in lookup[x]['prerequisites'] or lookup[x].get('paired')==code)
        return (0 if code in required else 1, len(domains[code]) if code in required else len(domains[code])+1, -links, TERMS.index(c['term']), code)
    order=sorted(codes,key=domain_size)
    credits={code:credit(lookup[code]) for code in codes}
    suffix_max=[0]*(len(order)+1)
    for i in range(len(order)-1,-1,-1):
        code=order[i];suffix_max[i]=suffix_max[i+1]+(credits[code] if domains[code] else 0)
    selected={};term_totals={t:0 for t in context['terms']};solutions=[]
    scores={(code,sec):session_scores(lookup[code],lookup[code]['sections'][sec],p,relevance) for code in codes for sec in domains[code]}
    career_scores={code:round(1000*relevance.get(code,0)) for code in codes}
    visited=0;node_limit=180000;deadline=time.monotonic()+6.0
    solution_limit=1600 if enumerate_term is not None else 500

    def valid_partial(code,section):
        c=lookup[code];events=c['sections'][section]
        if any(conflict(events,lookup[other]['sections'][sec]) for other,sec in selected.items()):return False
        for dep in c['prerequisites']:
            if dep in done:continue
            if dep in selected:
                if not before(lookup[dep]['term'],c['term']):return False
            elif dep in order and order.index(dep)<order.index(code):return False
        if set(c['exclusions'])&(set(selected)|done):return False
        if any(code in lookup[x]['exclusions'] for x in set(selected)|done if x in lookup):return False
        cap=context['caps'][c['term']]
        if cap and term_totals[c['term']]+credits[code]>cap:return False
        if assessment_violations([*selected,code],lookup,p):return False
        return True

    def final_valid():
        if sum(term_totals.values())!=target:return False
        if not required.issubset(selected):return False
        for term in context['terms']:
            if term_totals[term]<context['minimums'][term]:return False
        for code,sec in selected.items():
            c=lookup[code]
            if any(dep not in done and (dep not in selected or not before(lookup[dep]['term'],c['term'])) for dep in c['prerequisites']):return False
            pair=c.get('paired')
            if pair and pair not in done and pair not in selected:return False
        if calendar_violations(selected,courses,p,hard_only=True):return False
        if 'time' in strict and calendar_errors(selected,courses,lookup,p):return False
        if career_floor is not None and sum(career_scores[code] for code in selected)<career_floor:return False
        if calendar_floor is not None:
            cal_score=-round(normalized_cost(selected,courses,p)*1000000) if p.schedule_rules else 0
            if cal_score<calendar_floor:return False
        return True

    def score_labels():
        if objective in ('career','calendar'):return [objective]
        stages=list(priority_order) if priority_order else [d for tier in p.priority_tiers for d in tier]
        return list(dict.fromkeys(d for d in stages+[objective] if d in CHECKABLE_DIMENSIONS))+['balanced']

    labels=score_labels()

    def plan_score(chosen):
        if objective=='career':return (sum(career_scores[c] for c in chosen),)
        calendar_score=-round(normalized_cost(chosen,courses,p)*1000000) if p.schedule_rules else 0
        if objective=='calendar':return (calendar_score,)
        dims={d:0 for d in CHECKABLE_DIMENSIONS}
        for code,sec in chosen.items():
            vals=scores[code,sec]
            for d in dims:dims[d]+=vals[d]
        dims['time']+=calendar_score
        return tuple(dims[d] for d in labels[:-1])+(sum(dims.values()),)

    def visit(i,total):
        nonlocal visited
        visited+=1
        if feasibility_only and solutions:return
        if visited>node_limit or time.monotonic()>deadline:return
        if total>target or total+suffix_max[i]<target:return
        for term in context['terms']:
            cap=context['caps'][term]
            if cap and term_totals[term]>cap:return
        if i==len(order):
            if final_valid():
                chosen=dict(selected); score=plan_score(chosen)
                solutions.append((score,chosen))
                if len(solutions)>solution_limit:
                    solutions.sort(key=lambda item:item[0],reverse=True)
                    del solutions[solution_limit//2:]
            return
        code=order[i];c=lookup[code]
        for section in domains[code]:
            if valid_partial(code,section):
                selected[code]=section;term_totals[c['term']]+=credits[code]
                visit(i+1,total+credits[code])
                term_totals[c['term']]-=credits[code];selected.pop(code)
        if code not in required:visit(i+1,total)

    visit(0,0)
    #deduplicate and retain the highest-scoring distinct schedules found.
    unique={}
    for score,chosen in solutions:
        key=tuple(sorted(chosen.items()))
        if key not in unique or score>unique[key][0]:unique[key]=(score,chosen)
    ranked=sorted(unique.values(),key=lambda item:item[0],reverse=True)
    if enumerate_term is not None:
        if enumerate_term not in context['terms']:
            return [],['Cannot enumerate an unfinished term: '+str(enumerate_term)]
    else:
        ranked=ranked[:1 if feasibility_only else max(1,alternatives)]
    results=[];projected=set()
    for score,chosen in ranked:
        if enumerate_term is not None:
            signature=tuple(sorted((code,tuple(sorted((e['date'],e['start'],e['end'],e['location'],e['type'])
                for e in lookup[code]['sections'][section]))) for code,section in chosen.items()
                if lookup[code]['term']==enumerate_term))
            if signature in projected:continue
        if validate(chosen,courses,completed,p,strict_dimensions=strict_dimensions):continue
        totals={t:sum(credits[code] for code in chosen if lookup[code]['term']==t) for t in context['terms']}
        if enumerate_term is not None:
            projected.add(signature)
            results.append({'selected':chosen,'term_credits':totals,'compromises':explain_conflicts(chosen,courses,completed,p),'sort_scores':score})
            continue
        career_score=sum(career_scores[code] for code in chosen)
        calendar_score=-round(normalized_cost(chosen,courses,p)*1000000) if p.schedule_rules else 0
        results.append({'objective_vector':list(zip(labels,score)),'selected':chosen,'status':'Feasible (Python search)','calendar_score':calendar_score,'career_score':career_score,'credits':target,'terms':context['terms'],'term_credits':totals,'compromises':explain_conflicts(chosen,courses,completed,p,include_soft=False)})
    if enumerate_term is not None:
        if results:return results,[]
        return [],['Search limit reached; no term schedule found.' if visited>node_limit or time.monotonic()>deadline else 'No feasible term schedule found.']
    if not results:
        if visited>node_limit or time.monotonic()>deadline:
            return [],['Search limit reached.']
        return [],[f'No {target} credit plan was found. Check the completed course record.']
    return results,[]


def explain_conflicts(selected,courses,completed,p,include_soft=True):
    lookup={c['code']:c for c in courses};notes=[]
    def add(dim,code,msg):notes.append({'dimension':dim,'course':code,'message':msg})
    requested=p.must+p.course_order if include_soft else p.must
    for code in dict.fromkeys(requested):
        if code not in selected and code not in completed and code not in p.exclude:add('courses',code,f'Requested course {code} is not included.')
    for code in p.exclude:
        if code in selected:add('courses',code,f'Excluded course {code} was included.')
    for code,section in selected.items():
        events=lookup[code]['sections'][section];label=f'{code} {section}'
        for e in events:
            for dim,message in event_issues(e,p,include_soft,lookup[code]['term']):
                add(dim,code,f'{label}: {message}')
    for msg in assessment_violations(selected,lookup,p):add('courses','',msg)
    for msg in calendar_errors(selected,courses,lookup,p):add('time','',msg)
    notes.extend(calendar_violations(selected,courses,p))
    return list({(n['dimension'],n.get('course',''),n['message']):n for n in notes}.values())


DIMENSION_LABELS={'courses':'Courses','career':'Career','time':'Time','location':'Location','academic':'Academic rules'}
CHECKABLE_DIMENSIONS=('courses','time','location','career')

def event_issues(e,p,include_soft=True,term=None):
    day=date.fromisoformat(e['date']).weekday();a=minutes(e['start']);b=minutes(e['end'])
    is_class=e.get('type','Class')=='Class'
    checks=[(day in p.blocked_days,'meets on a blocked weekday'),(a<p.earliest,'starts too early'),(b>p.latest,'finishes too late')]
    checks += [(w['day']==day and a<int(w['end']) and int(w['start'])<b,'overlaps a blocked time window') for w in p.blocked_windows]
    if include_soft:
        windows=[w for w in p.preferred_windows if w['day']==day]
        checks += [(day in p.avoid_days,'meets on an avoided weekday'),(p.avoid_morning and a<720,'has morning meetings'),(p.prefer_evening and a<1080,'has daytime meetings'),(p.prefer_afternoon and is_class and (a<720 or b>1080),'outside preferred afternoon hours'),(bool(windows) and is_class and not any(int(w['start'])<=a and b<=int(w['end']) for w in windows),'outside preferred time windows')]
    issues=[('time',msg) for violated,msg in checks if violated]
    for rule in p.scoped_time_rules:
        if not is_class or term not in rule['terms'] or day not in rule['days']:continue
        start,end=rule['start'],rule['end']
        if rule['action']=='avoid' and a<end and start<b:
            issues.append(('time','overlaps a restricted time in this term'))
        elif rule['action']=='prefer' and include_soft and not (start<=a and b<=end):
            issues.append(('time','outside preferred hours in this term'))
    if is_class and (campus(e) in p.excluded_locations or ((include_soft or p.hard_location) and preferred_campuses(p) and campus(e) not in preferred_campuses(p))):issues.append(('location',f'meets at {campus(e)}, outside campus requests'))
    return issues

def time_preference_cost(events,p,term=None):
    return sum(dim=='time' for e in events for dim,_ in event_issues(e,p,term=term))


def review_request(courses,completed,p,relevance):
    context=planning_context(courses,completed,p)
    order=[d for tier in p.priority_tiers for d in tier]
    order=list(dict.fromkeys(order+list(DIMENSIONS)))
    active=set()
    if p.course_order:active.add('courses')
    if (p.avoid_days or p.preferred_windows or p.avoid_morning or p.prefer_evening
        or p.prefer_afternoon or p.max_days is not None or p.consecutive_days or p.scoped_time_rules
        or p.schedule_rules):active.add('time')
    if preferred_campuses(p):active.add('location')
    if (p.career or p.learning_goals) and any(relevance.values()):active.add('career')
    strict=[]
    career_floor=None;calendar_floor=None
    base={'plans':[],'errors':[],'strict_dimensions':strict,'priority_order':order,
          'interpreted_preferences':p.model_dump(),'relaxed':[]}
    if context['target']==0:return dict(base,status='complete')
    for dimension in order:
        if dimension not in active:continue
        if dimension=='career':
            reference,errors=solve(courses,completed,p,relevance,strict_dimensions=strict,
                objective='career',career_floor=career_floor,calendar_floor=calendar_floor)
            if not reference:return dict(base,status='error',errors=errors)
            career_floor=reference[0]['career_score']
            base['career_optimum']=career_floor
            continue
        trial=strict+[dimension]
        trial_calendar=calendar_floor
        if dimension=='time' and any(r.strength=='prefer' for r in p.schedule_rules):
            reference,errors=solve(courses,completed,p,relevance,strict_dimensions=trial,
                objective='calendar',career_floor=career_floor,calendar_floor=calendar_floor)
            if reference:trial_calendar=reference[0]['calendar_score']
        plans,errors=solve(courses,completed,p,relevance,strict_dimensions=trial,
            feasibility_only=True,priority_order=order,career_floor=career_floor,calendar_floor=trial_calendar)
        if plans:
            strict.append(dimension)
            calendar_floor=trial_calendar
            base['calendar_optimum']=calendar_floor
        elif any('Search limit reached' in e for e in errors):
            return dict(base,status='error',errors=errors)
        else:base['relaxed'].append(dimension)
    plans,errors=solve(courses,completed,p,relevance,strict_dimensions=strict,priority_order=order,
        career_floor=career_floor,calendar_floor=calendar_floor)
    if not plans:return dict(base,status='error',errors=errors)
    return dict(base,status='ready',plans=plans)


def ranked_sessions(courses,completed,p,relevance,selected=None,priority_order=()):
    selected=selected or {};lookup={c['code']:c for c in courses}
    context=planning_context(courses,completed,p)
    done=set(completed);selected_codes=set(selected)
    excluded_locations=bool(preferred_campuses(p) or p.excluded_locations)
    rows=[]
    calendar_courses=[c for c in courses if c['term'] in context['terms']]
    base_calendar_cost=normalized_cost(selected,calendar_courses,p) if p.schedule_rules else 0
    for c in courses:
        code=c['code']
        for section,events in c['sections'].items():
            reasons=[]
            if c['term'] not in context['terms']:reasons.append('Outside planning terms')
            if code in done:reasons.append('Already completed')
            for dep in c['prerequisites']:
                earlier=dep in selected and before(lookup[dep]['term'],c['term'])
                if dep not in done and not earlier:reasons.append('Prerequisite: '+dep)
            if set(c['exclusions'])&(done|selected_codes):reasons.append('Course exclusion applies')
            plan_conflicts=[other for other,sec in selected.items() if other!=code and other in lookup and conflict(events,lookup[other]['sections'][sec])]
            if plan_conflicts:reasons.append('Clashes with '+', '.join(sorted(plan_conflicts))+' in this alternative')
            strict_time=sum(dim=='time' for e in events for dim,_ in event_issues(e,p,False,c['term']))
            time_cost=time_preference_cost(events,p,c['term'])
            location_cost=sum(campus_mismatch(e,p) for e in events if e.get('type','Class')=='Class') if excluded_locations else 0
            matches=session_scores(c,events,p,relevance,time_cost=time_cost,location_cost=location_cost)
            calendar_detail=''
            if p.schedule_rules:
                candidate=dict(selected);candidate[code]=section
                difference=normalized_cost(candidate,calendar_courses,p)-base_calendar_cost
                matches['time']-=round(1000*difference)
                calendar_detail=' Calendar requests: '+'; '.join(rule_summary(r) for r in p.schedule_rules)+'. '
                calendar_detail+=('This session increases calendar-pattern penalties in this alternative.' if difference>1e-9 else 'This session improves calendar-pattern fit in this alternative.' if difference< -1e-9 else 'This session does not increase calendar-pattern penalties in this alternative.')
            preference_violations=int(time_cost>0)+int(location_cost>0)
            score=score_terms(matches,p,priority_order,required=c.get('kind')=='Required')
            if c.get('kind')=='Required':
                score+=(preference_violations,-matches['time']-matches['location'])
            else:
                score+=(int(code in p.exclude)+preference_violations,-float(relevance.get(code,0.0)),bool(reasons))
            rows.append({'code':code,'section':section,'course':c,'events':events,'selected':selected.get(code)==section,'reasons':reasons,'score':score,'time_conflicts':strict_time,'location_conflicts':location_cost,'plan_conflicts':plan_conflicts,'content_relevance':float(relevance.get(code,0.0)),'calendar_detail':calendar_detail})
    forced=set(p.must)&set(selected)
    anchors={row['code']:row['score'] for row in rows if row['selected']}
    for row in rows:row['pinned']=row['code'] in forced
    def display_key(row):
        scope=(TERMS.index(row['course']['term']),row['course'].get('kind','Elective'))
        if row['code'] in forced:
            return scope+(0,anchors[row['code']],row['code'],not row['selected'],row['score'],row['section'])
        return scope+(1 if row['selected'] else 2,row['score'],row['code'],False,(),row['section'])
    rows.sort(key=display_key)
    term_ranks={}
    for row in rows:
        group=(row['course']['term'],row['course'].get('kind','Elective'))
        term_ranks[group]=term_ranks.get(group,0)+1
        row['rank']=term_ranks[group]
    return rows


def review_windows(courses,completed,p,relevance):
    rule=getattr(p,'internship',None)
    if not rule:
        return review_request(courses,completed,p,relevance),[]
    starts=[rule.first_day] if rule.first_day is not None else range(7 if rule.weekends else max(0,6-rule.days))
    rows=[];reviews=[];names=['Mon','Tue','Wed','Thu','Fri','Sat','Sun']
    for start in starts:
        days=[(start+i)%7 for i in range(rule.days)]
        if not rule.weekends and any(day>=5 for day in days):continue
        candidate=p.model_copy(update={'reserved_days':days})
        review=review_request(courses,completed,candidate,relevance)
        reviews.append(review)
        plans=review.get('plans') or []
        rows.append({'Internship':'–'.join((names[start],names[days[-1]])),
            'Reserved hours':f'{rule.start//60:02}:{rule.start%60:02}–{rule.end//60:02}:{rule.end%60:02}',
            'Result':review['status'],'Courses or next step':', '.join(plans[0]['selected']) if plans else
                review.get('message') or ' '.join(review.get('errors',[]))})
    for status in ('ready','complete','pending','error'):
        for review in reviews:
            if review['status']!=status:continue
            if status=='ready':
                review['term_contexts']=[{key:r.get(key) for key in ('interpreted_preferences','strict_dimensions','career_optimum','calendar_optimum','priority_order')}
                    for r in reviews if r['status']=='ready']
            return review,rows
    return {'status':'error','errors':['No internship block fits the requested days. Revise the internship weekdays or allow weekends.'],'plans':[]},rows
