function mountV42(data, controller) {
  const node = (tag, cls, value) => { const el=document.createElement(tag); if(cls) el.className=cls; if(value!==undefined) el.textContent=value; return el; };
  const amount = n => n===null || n===undefined ? "—" : Number(n).toLocaleString("en-US");
  const compact = n => n===null || n===undefined ? "—" : n>=1000 ? (n/1000).toFixed(1)+"k" : String(n);
  const elapsed = n => n===null || n===undefined ? "—" : pfElapsed(Math.round(n*1e6));
  const priority = (value, scale) => scale==="named-v1" ? value : "legacy score "+value+" (larger numbers first)";
  const root=node("section","pf-v42 pf-panel");root.id="pf-v42";root.setAttribute("aria-label","Memory and historical review overview");
  const top=node("div","pf-v42-head");top.append(node("h2","",data.title),node("span","pf-tag","Entire recording"));root.append(top);
  const s=data.summary, metrics=node("div","pf-v42-metrics");
  const ownerInput=s.owner_input??s.input,ownerCached=s.owner_cached??s.cached;
  const last=data.handovers.at(-1), percent=ownerInput?100*ownerCached/ownerInput:0;
  for(const [value,label,detail] of [
    [(s.completed+s.failed)+" / "+s.models,"Model requests settled",s.failed+" failed · "+s.unsettled+" unsettled"],
    [s.usage_reported?percent.toFixed(1)+"%":"—",s.owner_input===undefined?"Provider cache credit":"Owner cache credit",s.usage_reported?compact(ownerCached)+" / "+compact(ownerInput)+" input tokens"+(s.owner_input===undefined?"":" · helpers listed under Calls"):"Usage not reported"],
    [last?compact(last.before)+" → "+compact(last.after):String(data.reviews.length),last?"Working context after handover":"Historical reviews",last?"Actual adopted view; request instructions excluded":"Reports and application are tracked separately"],
    [s.active_seconds===null?elapsed(s.elapsed_seconds):elapsed(s.active_seconds),s.active_seconds===null?"Recorded elapsed time":"Active run sessions",s.active_seconds===null?"Overlapping operations are not CPU time":elapsed(s.pause_seconds)+" runner pause · "+elapsed(s.elapsed_seconds)+" total"],
  ]) { const metric=node("div","pf-v42-metric");metric.append(node("strong","",value),node("span","",label),node("small","",detail));metrics.append(metric); }
  root.append(metrics);
  const nav=node("div","pf-v42-tabs");nav.setAttribute("role","tablist");nav.setAttribute("aria-label","v4.2 inspection views");
  const body=node("div","pf-v42-body");body.id="pf-v42-body";body.setAttribute("role","tabpanel");
  const buttons=[];
  const jump=(event,label="Open receipt",detail=false)=>{const b=node("button","pf-v42-link",label+" #"+event);b.type="button";b.addEventListener("click",()=>controller.select(event,detail));return b;};
  function textBlock(host,title,value,open=false,code=false) {
    if(!value) return;
    const d=node("details","pf-v42-text"), summary=node("summary","",title), pre=node("pre",code?"pf-v42-code":"",value);
    d.open=open;d.append(summary,pre);host.append(d);
  }
  function expand(card,item,kind) {
    const button=node("button","pf-v42-expand","Read saved content");button.type="button";
    const content=node("div","pf-v42-content");content.hidden=true;
    button.addEventListener("click",async()=>{
      content.hidden=!content.hidden;button.setAttribute("aria-expanded",String(!content.hidden));
      button.textContent=content.hidden?"Read saved content":"Hide saved content";
      if(content.hidden || content.dataset.loaded) return;
      content.textContent="Loading saved content…";
      try {
        const payload=await recordedJSON(item.detail);content.replaceChildren();
        if(kind==="answers") {
          textBlock(content,"Substantive choices and changes",payload.changes,true);
          textBlock(content,"Exact proposed answer",payload.body,true);
          textBlock(content,"Findings snapshot",payload.findings);
          for(const assessment of payload.assessments||[]) textBlock(content,"Assessment #"+assessment.event+" · "+assessment.action+(assessment.delivered?" · delivered":" · not delivered"),assessment.text,true);
        } else if(kind==="reviews") {
          textBlock(content,"Why this change was proposed",payload.reason,true);
          for(const report of payload.reports||[]) textBlock(content,"Delivered assessment #"+report.event,report.text,true);
          if(!payload.reports?.length) content.append(node("p","pf-muted","No delivered assessment recorded."));
          textBlock(content,"Original definition",payload.original_definition);
          textBlock(content,"Exact proposal",payload.proposed_definition);
        } else if(kind==="board") {
          textBlock(content,"Question and purpose",payload.question,true);
          textBlock(content,"Expectations and useful tests",payload.expectations,true);
          textBlock(content,"Latest lead decision",payload.decision,true);
          for(const report of payload.submissions||[]) {
            textBlock(content,"Worker report #"+report.event,report.text,true);
            if(report.followups?.length) textBlock(content,"Proposed follow-ups",report.followups.map(p=>Object.entries(p).map(([k,v])=>k+": "+(k==="priority"?priority(v,report.followup_priority_scale):v)).join("\n")).join("\n\n"),true);
          }
        } else if(kind==="memory") {
          textBlock(content,"Exact changes",payload.diff,true,true);
          textBlock(content,"Accepted Markdown",payload.after);
          textBlock(content,"Previous version",payload.before);
        } else if(kind==="recall") {
          textBlock(content,"Retrieved saved content",payload.content,true);
          if(payload.warnings?.length) textBlock(content,"Coverage warnings",payload.warnings.join("\n"),true);
        } else {
          textBlock(content,"Owner alignment assessment",payload.assessment,true);
          if(payload.rejection) textBlock(content,"Recorded rejection",JSON.stringify(payload.rejection,null,2),true);
        }
        content.dataset.loaded="true";
      } catch(error) {content.textContent=error.message;}
    });
    button.setAttribute("aria-expanded","false");card.append(button,content);
  }
  function card(title,status) {const el=node("article","pf-v42-card"), h=node("div","pf-v42-card-head");h.append(node("h3","",title),node("span","pf-tag",status));el.append(h);return el;}
  function links(card,values) {const row=node("div","pf-v42-links");for(const [event,label] of values) if(event) row.append(jump(event,label));card.append(row);}
  function draw(kind) {
    body.replaceChildren();
    for(const b of buttons) {const selected=b.dataset.v42===kind;b.setAttribute("aria-selected",String(selected));b.tabIndex=selected?0:-1;if(selected)body.setAttribute("aria-labelledby",b.id);}
    if(kind==="overview") {
      body.append(node("p","pf-v42-caption","Follow investigation cards, historical consultations, accepted memory revisions and context handovers."));
      const row=node("div","pf-v42-links");
      for(const item of data.reviews) row.append(jump(item.event,item.label));
      for(const item of data.board||[]) row.append(jump(item.event,item.id+" · "+item.title));
      for(const item of data.handovers) row.append(jump(item.event,"Context handover"));
      body.append(row,node("p","pf-muted","Select a tab for exact proposals, delivered assessments, memory diffs and recall coverage. The timeline below keeps the original operations and receipt links."));
    } else if(kind==="answers") {
      for(const item of data.answers||[]) {
        const el=card(item.id+" · "+item.lead,item.status);
        el.append(node("p","pf-muted",item.published?(item.body_exact?"Published body exactly matches candidate.":"Published body differs; inspect receipts."):"Not published as a final answer."));
        links(el,[[item.event,"Candidate"],...item.assessments.map(a=>[a.event,"Assessment · "+a.action]),[item.published,"User delivery"]]);
        expand(el,item,kind);body.append(el);
      }
    } else if(kind==="reviews") {
      for(const item of data.reviews) {
        const el=card(item.label+" · "+item.path,item.state);
        el.append(node("p","pf-muted",item.owner+" · "+item.base_revision+" → proposed "+item.proposed_status));
        if(item.prefix) el.append(node("p","pf-v42-prefix","Inherited native prefix: instructions "+(item.prefix.instructions?"exact":"changed")+" · tools "+(item.prefix.tools?"exact":"changed")+" · history "+(item.prefix.input?"exact":"changed")));
        links(el,[[item.checkpoint,"Definition checkpoint"],[item.event,"Proposal"],...item.reports.map(r=>[r.event,"Delivered report"]),[item.applied,"Applied revision"],[item.first_call,"First reviewer call"]]);
        expand(el,item,kind);body.append(el);
      }
    } else if(kind==="board") {
      body.append(node("p","pf-muted","Named priorities, highest first: critical (essential requirement blocked), high (material to the answer), normal (supporting investigation), low (optional refinement). Historical numeric scores are labeled separately."));
      for(const item of data.board||[]) {
        const el=card(item.id+" · "+item.title,item.status);
        el.append(node("p","pf-muted",item.owner+" · "+priority(item.priority,item.priority_scale)+" · revision "+item.version+(item.parents?.length?" · follows "+item.parents.join(", "):"")));
        links(el,[[item.event,"Created"],[item.checkpoint,"Assignment checkpoint"],...(item.submissions||[]).map(r=>[r.event,"Submission"]),...(item.decisions||[]).map(r=>[r.event,"Lead "+r.action])]);
        expand(el,item,kind);body.append(el);
      }
    } else if(kind==="memory") {
      for(const item of data.revisions) {
        const el=card(item.revision+" · "+item.path,item.status||"Accepted");
        el.append(node("p","pf-muted","Editor: "+item.editor+" · owner: "+item.owner+(item.review?" · review "+item.review:"")));
        links(el,[[item.event,"Revision"],[item.checkpoint,"Authoring turn"]]);expand(el,item,kind);body.append(el);
      }
    } else if(kind==="recall") {
      for(const item of data.recalls) {
        const el=card(item.query,item.status);
        el.append(node("p","pf-muted",item.owner+" · "+item.purchases+" new model calls · "+item.cache_hits+" reused shards · "+amount(item.tokens)+" returned tokens"));
        links(el,[[item.event,"Recall request"],[item.end,"Completed result"]]);expand(el,item,kind);body.append(el);
      }
    } else if(kind==="handovers") {
      for(const item of data.handovers) {
        const el=card(item.owner+" · "+amount(item.before)+" → "+amount(item.after)+" working tokens",item.status);
        el.append(node("p","pf-muted","Baseline history #"+item.base_through+" · adopted through #"+item.retired_through+". The original context remains in the recording."));
        links(el,[[item.event,"Start"],[item.check,"Alignment check"],[item.promotion,"Promotion"]]);expand(el,item,kind);body.append(el);
      }
    } else {
      body.append(node("p","pf-muted","Provider-reported input/cache tokens. A preserved prefix permits reuse but does not guarantee a cache hit. History cache is reported separately where available."));
      const wrap=node("div","pf-v42-call-scroll"), table=node("table","pf-table"), head=node("thead"), hr=node("tr");
      for(const label of ["Request","Actor / purpose","Input","Cached","History cached","Output"]) hr.append(node("th","",label));
      head.append(hr);table.append(head);const rows=node("tbody");
      for(const item of data.calls) {const tr=node("tr"), td=node("td");td.append(jump(item.event,"Request"));tr.append(td,node("td","",item.actor+" · "+(item.persona||item.profile)+" / "+item.purpose));for(const n of [item.input,item.cached,item.history_cached,item.output]) tr.append(node("td","pf-mono",amount(n)));rows.append(tr);}
      table.append(rows);wrap.append(table);body.append(wrap);
    }
    if(!body.childNodes.length) body.append(node("p","pf-muted","No such operations were recorded in this run."));
  }
  const choices=[["overview","Overview"],["answers","Answers · "+(data.answers||[]).length],["board","Tasks · "+(data.board||[]).length],["reviews","Reviews · "+data.reviews.length],["memory","Memory · "+data.revisions.length],["recall","Recall · "+data.recalls.length],["handovers","Handovers · "+data.handovers.length],["calls","Calls · "+data.calls.length]];
  for(const [key,label] of choices) {const b=node("button","",label);b.type="button";b.id="pf-v42-tab-"+key;b.dataset.v42=key;b.setAttribute("role","tab");b.setAttribute("aria-controls",body.id);b.addEventListener("click",()=>draw(key));buttons.push(b);nav.append(b);}
  nav.addEventListener("keydown",event=>{if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;event.preventDefault();event.stopPropagation();const current=buttons.indexOf(document.activeElement);const next=event.key==="Home"?0:event.key==="End"?buttons.length-1:(current+(event.key==="ArrowRight"?1:-1)+buttons.length)%buttons.length;buttons[next].focus();draw(buttons[next].dataset.v42);});
  root.append(nav,body);document.querySelector(".pf-grid").before(root);draw("overview");
}
