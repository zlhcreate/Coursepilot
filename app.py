from html import escape as h
from pathlib import Path
from datetime import date,timedelta
import os,hashlib
import pandas as pd
import streamlit as st
from catalog import load_catalog
from preferences import parse,Preferences
from planner import campus,minutes,solve,review_windows,validate,credit,DIMENSION_LABELS,ranked_sessions,planning_context,DEFAULT_CAPS,term_label
from rag import Retriever
from ai_client import PROVIDERS,HKUST_CHAT_MODELS,OPENAI_CHAT_MODELS,EMBEDDING_MODELS,get_api_key,provider_config,safe_api_error

ROOT=Path(__file__).resolve().parent
PUBLIC_MODE=os.environ.get('COURSEPILOT_PUBLIC','0')=='1'
st.set_page_config(page_title='CoursePilot', layout='wide')

def display_location(event):
    if ' '.join(event['location'].lower().split())=='room tbc' and event.get('type','Class')!='Exam':
        return 'Admiralty (room TBC)'
    label=campus(event)
    if event.get('type','Class')=='Class' and label!='Unknown' and label.lower() not in event['location'].lower():
        return label+' · '+event['location']
    return event['location']

def events_for(selected,courses,term=None):
    out=[]
    for c in courses:
        if c['code'] in selected and (term is None or c['term']==term):
            for e in c['sections'][selected[c['code']]]:out.append(dict(e,location=display_location(e),code=c['code'],section=selected[c['code']],title=c['title'],teacher=c['teacher'],term=c['term']))
    return sorted(out,key=lambda e:(e['date'],e['start']))
def meeting_groups(events):
    groups={}
    for e in events:
        key=(date.fromisoformat(e['date']).weekday(),e['start'],e['end'],e['location'],e['type'])
        groups.setdefault(key,[]).append(e['date'])
    rows=[]
    for (weekday,start,end,location,kind),dates in sorted(groups.items()):
        rows.append({'weekday':['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][weekday],'start':start,'end':end,'location':display_location({'location':location,'type':kind}),'type':kind,'dates':sorted(set(dates))})
    return rows

def weekly(events,week):
    days=[week+timedelta(days=i) for i in range(7)]
    current=[e for e in events if e['date'] in {d.isoformat() for d in days}]
    start=min([480]+[(minutes(e['start'])//60)*60 for e in current])
    end=max([1380]+[((minutes(e['end'])+59)//60)*60 for e in current]);end=min(1440,end)
    scale=.6;axis_height=(end-start)*scale
    css="""<style>
.cp-calendar-wrap{overflow-x:auto;width:100%;font-family:system-ui;color:#183a4c}
.cp-calendar{min-width:650px;width:100%;border:1px solid #d7e2e8;border-radius:10px;overflow:hidden;background:#fff;box-sizing:border-box}
.cp-cal-head,.cp-cal-grid{display:grid;grid-template-columns:55px repeat(7,minmax(0,1fr))}
.cp-cal-head{background:#edf3f7;font-size:14px;font-weight:650;text-align:center}
.cp-cal-head>div{padding:9px 3px;border-right:1px solid #dce5ec}.cp-cal-head small{display:block;font-weight:400;font-size:12px;margin-top:3px}
.cp-time-axis,.cp-day{position:relative;border-right:1px solid #e0e8ed;box-sizing:border-box}
.cp-time-axis{background:#f8fafc}.cp-time-label{position:absolute;left:5px;font-size:12px;color:#667f90;transform:translateY(-50%)}
.cp-hour-line{position:absolute;left:0;right:0;border-top:1px solid #e8eef2}.cp-half-line{position:absolute;left:0;right:0;border-top:1px dotted #eef2f5}
.cp-time-event{position:absolute;left:3px;right:3px;box-sizing:border-box;border-left:3px solid #168477;background:#e6f3ef;border-radius:5px;padding:5px;overflow:hidden;overflow-wrap:anywhere;font-size:13px;line-height:1.25}
.cp-time-event b{display:block;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.cp-time-event small{display:block;font-size:12px;margin-top:4px}.cp-time-exam{background:#fff0d8;border-color:#ba781c}
@media print{.cp-calendar{break-inside:avoid}.cp-calendar-wrap{overflow:visible}}
</style>"""
    heads='<div>Time</div>'+''.join('<div>'+d.strftime('%a')+'<small>'+d.strftime('%d %b')+'</small></div>' for d in days)
    labels=''
    for tick in range(start,end+1,60):
        top=(tick-start)*scale
        if tick==start:top+=8
        elif tick==end:top-=7
        labels+=f'<span class="cp-time-label" style="top:{top}px">{tick//60:02d}:00</span>'
    columns=[f'<div class="cp-time-axis" style="height:{axis_height}px">'+labels+'</div>']
    for day in days:
        body=''
        for tick in range(start,end,30):
            line='cp-hour-line' if tick%60==0 else 'cp-half-line'
            body+=f'<div class="{line}" style="top:{(tick-start)*scale}px"></div>'
        for e in current:
            if e['date']!=day.isoformat():continue
            top=(minutes(e['start'])-start)*scale;height=(minutes(e['end'])-minutes(e['start']))*scale
            tooltip=h(e['code']+' '+e['section']+' · '+e['start']+'–'+e['end']+' · '+e['location'],quote=True)
            klass='cp-time-event'+(' cp-time-exam' if e['type']=='Exam' else '')
            body+=f'<div class="{klass}" data-start="{h(e["start"])}" data-end="{h(e["end"])}" style="top:{top}px;height:{height}px" title="{tooltip}" role="group" aria-label="{tooltip}"><b>{h(e["code"])}</b><span>{h(e["section"])}</span><small>{h(e["start"])}–{h(e["end"])}</small><small>{h(e["type"])} · {h(e["location"])}</small></div>'
        columns.append(f'<div class="cp-day" style="height:{axis_height}px">'+body+'</div>')
    return css+f'<div class="cp-calendar-wrap"><div class="cp-calendar" data-axis-start="{start}"><div class="cp-cal-head">'+heads+'</div><div class="cp-cal-grid">'+''.join(columns)+'</div></div></div>'


@st.cache_data
def catalog(version):return load_catalog(ROOT)
version=tuple((str(p),p.stat().st_mtime_ns) for p in sorted((ROOT/'knowledge').rglob('*.docx')) if not p.name.startswith('~$'))
courses=catalog(version);lookup={c['code']:c for c in courses};targets=courses
if 'loaded' not in st.session_state:
    for key,value in {'completed':[],'goal':'','cap1':8,'cap2':6}.items():st.session_state.setdefault(key,value)
    st.session_state.setdefault('term_caps',dict(DEFAULT_CAPS,Spring_1=st.session_state.cap1,Spring_2=st.session_state.cap2))
    st.session_state.update(loaded=True,results=[],review=None,decisions=[],relaxed=[],priority_order=[],last_error=[],relevance={},revision=0,pref=None)
ss=st.session_state
ss.setdefault('term_caps',dict(DEFAULT_CAPS,Spring_1=ss.get('cap1',8),Spring_2=ss.get('cap2',6)))
if ss.get('ui_schema')!='priority-order-v15':
    ss.update(results=[],review=None,decisions=[],relaxed=[],priority_order=[],last_error=[],relevance={},revision=0,pref=None,ui_schema='priority-order-v15')
ss.setdefault('request_text',ss.goal)
signature=hashlib.sha256(('priority-order-v15'+str(version)+str((ROOT/'planner.py').stat().st_mtime_ns)).encode()).hexdigest()

def invalidate():
    ss.pop('term_explanation_cache',None)
    ss.pop('term_option_cache',None)
    ss.pop('_request_retriever',None)
    ss.pop('intent_audit',None)
    ss.update(results=[],review=None,decisions=[],relaxed=[],priority_order=[],last_error=[],pref=None,relevance={},course_relevance={},ranking_mode='',mode='')
    ss.revision=ss.get('revision',0)+1
    for key in list(ss):
        if key in ('timetable_term','timetable_week','course_term') or key.startswith(('conflict_','plan_choice_','session_')):
            del ss[key]

def sync_plan_term(source,target):
    ss[target]=ss[source]
    ss.pop('timetable_week',None)

def reset_review():
    ss.request_text=''
    ss.goal=''
    invalidate()

def activate_review(review):
    prior_windows=(ss.get('review') or {}).get('internship_windows',[])
    ss.pop('term_option_cache',None)
    ss.pop('term_explanation_cache',None)
    if 'interpreted_preferences' in review:
        ss.pref=review['interpreted_preferences']
        ss.priority_order=review.get('priority_order',[])
    ss.relaxed=review.get('relaxed',[])
    ss.decisions=[{'relaxed':ss.relaxed}] if ss.relaxed else []
    ss.review=review
    if prior_windows and not review.get('internship_windows'):
        review['internship_windows']=prior_windows
    ss.results=review.get('plans',[]) if review['status']=='ready' else []
    ss.last_error=review.get('errors',[])
    ss.revision+=1
    if ss.results:
        grounded=ss.get('_request_retriever')
        if grounded is None:raise ValueError('Retrieval context expired. Submit the request again.')
        ss.pop('term_explanation_cache',None)

if ss.get('dataset_signature')!=signature:
    invalidate();ss.dataset_signature=signature

with st.sidebar:
    st.title('CoursePilot')
    st.subheader('Academic record')
    st.caption('Select courses you have passed.')
    completed=[]
    for term in ['Fall_1','Fall_2','Spring_1','Spring_2']:
        term_courses=[c for c in courses if c['term']==term]
        if not term_courses:continue
        labels={c['code']:c['code']+' · '+c['title'] for c in term_courses}
        selected=st.multiselect(
            term.replace('_',' Term '), list(labels),
            default=[code for code in ss.completed if code in labels],
            format_func=labels.get, key='completed_'+term,
        )
        completed.extend(selected)
    st.divider()
    credit_area=st.empty()
    scope=planning_context(courses,completed)
    caps={}
    st.subheader('Credit limits')
    for term in scope['terms']:
        minimum=4 if term in ('Fall_2','Spring_1') else 0
        value=int(ss.term_caps.get(term,DEFAULT_CAPS[term]))
        caps[term]=st.number_input(term_label(term)+' credit cap (0 = not set)',min_value=0,max_value=30,value=8 if term=='Fall_1' else value,step=2,disabled=term=='Fall_1',key='cap_'+term,help='Fixed at 8 credits.' if term=='Fall_1' else ('Use 0 for no cap, or at least 4. This term must include at least 4 credits.' if minimum else 'Use 0 for no cap.'))
        if caps[term] and caps[term]<minimum:st.error(term_label(term)+' cap must be 0 or at least 4 credits.')
    if not scope['terms']:st.caption('All terms are marked completed.')
    with st.expander('Credit Details'):
        st.caption('Details:')
        st.dataframe(pd.DataFrame([{'Course':c['code'],'Credits':c['credits']} for c in courses]),hide_index=True,use_container_width=True)

    with st.expander('AI settings'):
        providers=list(PROVIDERS)
        preferred_provider=os.environ.get('COURSEPILOT_PROVIDER','HKUST GenAI')
        if preferred_provider not in providers:preferred_provider=providers[0]
        if ss.get('ai_provider') not in providers:ss.ai_provider=preferred_provider
        provider=st.selectbox('API provider',providers,key='ai_provider')
        config=provider_config(provider)
        base_url=config['base_url'];auth_mode=config['auth_mode']
        try:secret_store=st.secrets
        except Exception:secret_store=None
        api_key=get_api_key(provider,secret_store)
        chat_models=HKUST_CHAT_MODELS if provider=='HKUST GenAI' else OPENAI_CHAT_MODELS
        default_chat='gpt-4.1-mini' if 'gpt-4.1-mini' in chat_models else chat_models[0]
        current_chat=ss.get('language_model_choice',default_chat)
        if current_chat not in chat_models:current_chat=default_chat
        ss.language_model_choice=current_chat
        llm_model=st.selectbox('Language model',chat_models,index=chat_models.index(current_chat),key='language_model_choice')
        default_embedding=os.environ.get('COURSEPILOT_EMBEDDING_MODEL','text-embedding-3-small')
        if default_embedding not in EMBEDDING_MODELS:default_embedding=EMBEDDING_MODELS[0]
        current_embedding=ss.get('embedding_model_choice',default_embedding)
        if current_embedding not in EMBEDDING_MODELS:current_embedding=default_embedding
        ss.embedding_model_choice=current_embedding
        embed_model=st.selectbox('Embedding model',EMBEDDING_MODELS,index=EMBEDDING_MODELS.index(current_embedding),key='embedding_model_choice')
        use_semantic=True
        settings_id=hashlib.sha256((provider+api_key+llm_model+embed_model).encode()).hexdigest()
        if ss.get('api_settings_id')!=settings_id:
            ss.api_settings_id=settings_id;invalidate()
if set(completed)!=set(ss.completed) or any(ss.term_caps.get(t)!=v for t,v in caps.items()):
    ss.completed=completed;ss.term_caps.update(caps);invalidate()
api_ready=bool(api_key.strip())
if not api_ready and (ss.results or ss.review):invalidate()
context=planning_context(courses,ss.completed,Preferences(term_caps=ss.term_caps))
targets=[c for c in courses if c['term'] in context['terms']]

st.title('Course planner')

with st.form('request'):
    goal=st.text_area('What would you like your academic year to look like?',key='request_text',placeholder='Please enter your mind about the courses',height=160)
    manual_priority=st.checkbox('Set preference priority manually',value=False)
    chosen_order=[]
    if manual_priority:
        chosen_order=st.multiselect(
            'Preference priority (select from highest to lowest)',
            ['courses','career','time','location'],
            default=[],
            format_func=lambda d:DIMENSION_LABELS[d],
            placeholder='Select the four priorities in order',
        )
    submit_col,reset_col,_=st.columns([1,1,4])
    submit=submit_col.form_submit_button('Submit',type='primary',use_container_width=True,disabled=not api_ready)
    reset_col.form_submit_button('Reset',on_click=reset_review,use_container_width=True)
st.caption('Only unfinished terms are planned. Preferences are applied in priority order; academic rules and explicit restrictions remain enforced.')

if submit:
    ss.goal=goal
    invalidate()
    if not api_ready:ss.last_error=['No API key is configured for the selected provider. Set it in the environment or Streamlit secrets.']
    elif not goal.strip():ss.last_error=['Please describe your course preferences before submitting.']
    elif manual_priority and (len(chosen_order)!=4 or set(chosen_order)!={'courses','career','time','location'}):
        ss.last_error=['Select all four preference priorities from highest to lowest, or turn off manual priority.']
    else:
        planning_stage='Starting course retrieval'
        try:
            with st.spinner('Checking whether your requests can be satisfied together…'):
                retriever=Retriever(courses,ROOT,api_key,embed_model,base_url,use_semantic,auth_mode)
                ss['_request_retriever']=retriever
                planning_stage='Searching the syllabus index'
                retrieval_evidence=retriever.search(goal,k=8)
                ss.intent_audit=[]
                planning_stage='Interpreting your request with the language model'
                p,mode=parse(goal,courses,api_key,llm_model,base_url,auth_mode,evidence=retrieval_evidence,audit_log=ss.intent_audit)
                if manual_priority:
                    p.priority_tiers=[[d] for d in chosen_order]
                p.term_caps=ss.term_caps.copy()
                planning_stage='Ranking courses by learning goals'
                content_scores=retriever.rank_courses(p.learning_goals)
                relevance={c['code']:max(0.0,content_scores.get(c['code'],0.0)) for c in targets}
                high=max(relevance.values(),default=1) or 1
                ss.relevance={k:v/high for k,v in relevance.items()}
                ss.course_relevance=content_scores
                ss.ranking_mode='Semantic content relevance'
                ss.pref=p.model_dump();ss.mode=retriever.mode+' · '+mode
                planning_stage='Searching for a compatible timetable'
                review,window_rows=review_windows(courses,ss.completed,p,ss.relevance)
                review['internship_windows']=window_rows
                activate_review(review)
        except Exception as e:
            ss.results=[];ss.review=None
            if type(e).__name__ in ('APITimeoutError','TimeoutError'):
                ss.last_error=['The provider timed out during: '+planning_stage+'. Retry or select another supported model.']
            elif type(e).__name__ in ('AuthenticationError','PermissionDeniedError','NotFoundError','BadRequestError','RateLimitError','APIConnectionError'):ss.last_error=[safe_api_error(e)]
            elif type(e).__name__ in ('IntentError','RetrievalError'):ss.last_error=[str(e)]
            elif isinstance(e,ValueError):ss.last_error=['A retrieved value or AI response could not be processed. No timetable was generated. Please retry. If this continues, check the course data and selected model.']
            else:ss.last_error=['Planning could not complete ('+type(e).__name__+'). Check the selected provider, API key and models.']

if ss.pref and ss.pref.get('open_questions'):
    st.info('Provisional plan based on the details understood so far. Still open: '+' '.join(ss.pref['open_questions']))
if ss.last_error or ss.review:
    st.subheader('Planning feedback')
if not api_ready:st.error('No API key is configured for the selected provider. Set it in the environment before planning.')
if ss.pref and Preferences(**ss.pref).latest==1080:
    st.caption('Evening / night is interpreted as 18:00 onward. Specify another cutoff in your request if needed.')
for message in ss.last_error:st.error(message)
review=ss.review
if review and review['status']=='ready' and ss.results:
    st.success(f'Your plan is ready.')
    if review.get('relaxed'):
        st.warning('Some preferences could not be fully satisfied: '+
            ', '.join(DIMENSION_LABELS[d] for d in review['relaxed'])+'.')
        for note in ss.results[0].get('compromises',[]):st.write('• '+note['message'])
elif context['target']==0:
    st.success('Your completed courses meet the 30 credit target. No additional plan is needed.')
if ss.priority_order:
    st.caption('Your chosen priority is '+' > '.join(DIMENSION_LABELS[d] for d in ss.priority_order))
if review and review.get('internship_windows'):
    st.dataframe(pd.DataFrame(review['internship_windows']),hide_index=True,use_container_width=True)

result=None
if ss.results:
    active_term=ss.get('timetable_term',ss.get('course_term',context['terms'][0]))
    if active_term not in context['terms']:active_term=context['terms'][0]
    ss.timetable_term=active_term;ss.course_term=active_term
    timetable=st.container()
    ranking=st.expander('Course rankings')
    with timetable:
        st.subheader('Your timetable')
        with st.container(border=False,key='timetable_panel'):
            term=st.selectbox('Half term',context['terms'],format_func=term_label,key='timetable_term',on_change=sync_plan_term,args=('timetable_term','course_term'))
            option_cache=ss.setdefault('term_option_cache',{})
            cache_key=(ss.revision,term)
            if cache_key not in option_cache:
                distinct={}
                def add_option(plan,prefs,strict_dimensions=()):
                    signature=tuple(sorted((code,tuple(sorted((event['date'],event['start'],event['end'],event['location'],event['type'])
                        for event in lookup[code]['sections'][section]))) for code,section in plan['selected'].items()
                        if lookup[code]['term']==term))
                    distinct.setdefault(signature,(plan,prefs,tuple(strict_dimensions)))
                add_option(ss.results[0],ss.pref,ss.review.get('strict_dimensions',()))
                with st.spinner('Finding compatible '+term_label(term)+' schedules…'):
                    scopes=ss.review.get('term_contexts') or [ss.review]
                    for scope in scopes:
                        prefs=scope.get('interpreted_preferences') or ss.pref
                        choices,_=solve(courses,ss.completed,Preferences(**prefs),ss.relevance,
                            strict_dimensions=scope.get('strict_dimensions') or (),
                            career_floor=scope.get('career_optimum'),calendar_floor=scope.get('calendar_optimum'),
                            priority_order=scope.get('priority_order') or (),enumerate_term=term)
                        for choice in choices:add_option(choice,prefs,scope.get('strict_dimensions') or ())
                option_cache[cache_key]=list(distinct.values())
            options=option_cache[cache_key]
            index=st.selectbox(f'{term_label(term)} schedule ({len(options)} found)',range(len(options)),
                format_func=lambda i:'Alternative '+str(i+1),key=f'plan_choice_{ss.revision}_{term}')
            st.caption('Options are those found by the bounded Python search; additional compatible schedules may exist.')
            result,prefs,strict_dimensions=options[index]
            selected=result['selected'];p=Preferences(**prefs)
            errors=validate(selected,courses,ss.completed,p,strict_dimensions=strict_dimensions)
            if errors:
                ss.last_error=errors;ss.results=[];ss.review={'status':'error','errors':errors};st.rerun()
            events=events_for(selected,courses,term)
            weeks=sorted({date.fromisoformat(e['date'])-timedelta(days=date.fromisoformat(e['date']).weekday()) for e in events})
            if weeks:
                week=st.selectbox('Week beginning',weeks,key='timetable_week',format_func=lambda d:d.strftime('%d %b %Y'))
                st.html(weekly(events,week))
            else:st.info('No selected courses in this term.')
    with ranking:
        st.subheader('Course priority')
        with st.container(border=False,key='session_panel'):
            term_scope=st.selectbox('Course term',context['terms'],format_func=term_label,key='course_term',on_change=sync_plan_term,args=('course_term','timetable_term'))
            ranked=ranked_sessions(courses,ss.completed,p,ss.get('course_relevance',{}),selected,priority_order=ss.priority_order)
            rows=[row for row in ranked if row['course']['term']==term_scope]
            st.caption('Alternative '+str(index+1)+' · '+str(len(rows))+' ranked sessions · request fit')
            required_column,elective_column=st.columns(2,gap='small')
            for column,kind,title in [(required_column,'Required','Required'),(elective_column,'Elective','Electives')]:
                with column:
                    st.markdown('#### '+title)
                    st.caption('Ranked by your time and campus requests. All required courses remain mandatory.' if kind=='Required' else 'Ranked by all your requests and compatibility with this alternative, using your confirmed order.')
                    group_rows=[row for row in rows if row['course'].get('kind','Elective')==kind]
                    if not group_rows:st.caption('No '+('required courses' if kind=='Required' else 'electives')+' in this term.')
                    for row in group_rows:
                        c=row['course'];code=row['code'];section=row['section']
                        with st.container(border=False,key=f"course_card_{code}_{section}"):
                            st.checkbox(f"Rank {row['rank']} · {code} · {section}",value=row['selected'],disabled=True,key=f"session_{code}_{section}_{ss.revision}_{index}")
                            st.markdown('**'+c['title']+'**')
                            st.caption(c['teacher'])
                            for group in meeting_groups(row['events']):
                                st.caption(group['weekday']+' '+group['start']+'–'+group['end']+' · '+group['type']+' · '+group['location'])
                            if c['approval_required']:st.caption('Instructor screening / interview required')
                            if c['paired']:st.caption('Paired enrollment: '+c['paired'])
    cache=ss.setdefault('term_explanation_cache',{})
    explanation_key=(ss.revision,term,index,llm_model)
    if explanation_key not in cache:
        try:
            retriever=ss['_request_retriever']
            term_courses=[code for code in selected if lookup[code]['term']==term]
            evidence=[item for code in term_courses for item in retriever.search(ss.goal,k=1,code=code)]
            scope_key=('preferences',ss.revision,term,index,llm_model)
            if scope_key not in cache:
                cache[scope_key]=retriever.term_goals(
                    term,ss.goal,ss.decisions,result.get('compromises',[]),p.open_questions,llm_model)
            facts={
                'term':term,
                'applicable_preferences':cache[scope_key],
                'selected_courses':[{
                    'code':code,'section':selected[code],'title':lookup[code]['title'],
                    'kind':lookup[code]['kind'],
                    'meetings':meeting_groups(lookup[code]['sections'][selected[code]])
                } for code in term_courses],
                'credits':result.get('term_credits',{}).get(term,0)
            }
            with st.spinner('Writing the '+term_label(term)+' course explanation…'):
                cache[explanation_key]=retriever.plan_paragraph(facts,evidence,llm_model)
        except Exception:
            cache[explanation_key]=''
    explanation=cache[explanation_key]
    st.subheader(term_label(term)+' · Course explanation')
    if explanation:
        st.write(explanation)
    else:
        st.caption('The timetable is ready, but the AI explanation could not be generated.')
        if st.button('Retry explanation',key=f'retry_explanation_{ss.revision}_{term}_{index}'):
            cache.pop(explanation_key,None)
            cache.pop(('preferences',ss.revision,term,index,llm_model),None)
            st.rerun()
    st.divider()
if not result:
    st.info('Submit your course preferences to check feasibility and create a plan.')
completed_total=sum(credit(lookup[c]) for c in ss.completed)
with credit_area.container():
    st.metric('Completed Credits',f'{completed_total} / 30 credits')
    st.progress(min(completed_total/30,1.0))
