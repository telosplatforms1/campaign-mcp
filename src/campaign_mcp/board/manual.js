import { audienceText, reviewAudience } from './targeting.js';
import { manualReason, placementPlan, spendSummary } from './delivery.js';
import { h, icon } from './dom.js';

export function manualReview(board, item) {
  const box = h('section', {class:'ig-review', 'aria-label':'Campaign launch'});
  const body = h('div', {class:'ig-body'});
  const revision = board.data.revision;
  const current = () => box.isConnected && !board.pending.size && board.data.revision === revision;
  const provider = providerReview(board,item,current);
  if (provider && board.providerDrafts.inline_launch) {
    body.append(provider);
    setTimeout(()=>{ if (current()) provider.dispatchEvent(new Event('review')); },0);
  } else if (provider) {
    const go = h('button',{type:'button',class:'solid',onclick:() => {
      if (!current()) return;
      go.replaceWith(provider);
      provider.dispatchEvent(new Event('review'));
      provider.scrollIntoView({block:'nearest'});
    }},'Continue to launch');
    body.append(h('strong',{},'Creative approved'),h('p',{},'Review the account and spending limits before launch.'),go);
    box.setAttribute('aria-label','Platform setup');
  } else {
    body.append(h('strong',{},'Launch unavailable'),h('p',{},manualReason(board,item)));
  }
  box.append(body);
  return box;
}

function providerReview(board, item, current) {
  const root = h('section', {class:'field launch-flow',tabindex:'-1'}, h('strong',{},'Review campaign'));
  if (manualReason(board,item))
    return null;
  if (!item.spend || !item.targeting?.countries?.length)
    return h('p',{},'Set spend and at least one country to prepare a platform draft.');
  const fields = h('div',{class:'ig-body'});
  const controls = h('div',{class:'ig-body'});
  const feedback = h('p',{role:'status'});
  const inputs = {};
  function add(name, label, type='text') {
    inputs[name] = h('input',{type,autocomplete:'off',style:{width:'100%','min-height':'38px'}});
    fields.append(h('label',{class:'field'},label,inputs[name]));
  }
  add('account','Ad account ID');
  if (item.placement==='linkedin_post') add('group','Campaign group ID');
  if (item.placement==='x_post') {
    add('funding','Funding instrument ID');
    add('author','Promoted user ID');
    if (item.spend.period==='total') add('cap','Daily cap ('+item.spend.currency+')');
  }
  if (['facebook_post','instagram_post'].includes(item.placement)) add('page','Facebook Page ID');
  if (item.placement==='instagram_post') add('instagram','Instagram user ID');
  if ((inputs.funding || inputs.page) && !item.spend.schedule) {
    add('start','Starts (local time)','datetime-local');
    add('end','Ends (local time)'+(item.spend.period==='daily'?' · optional':''),'datetime-local');
  }
  if (item.placement === 'linkedin_post' && item.spend.period === 'total' && !item.spend.schedule?.end)
    return h('p',{},'Choose a start and end before preparing the draft.');
  const x = item.placement === 'x_post' && board.providerDrafts?.hosted;
  if (x) {
    if (!item.x_account) return h('p',{},'Choose an X ad account in placement settings and review the updated ad.');
    const {account,ad_connection_id,label,name} = item.x_account;
    inputs.account.value=account;
    inputs.account.readOnly=true;
    root.append(h('strong',{},label+' · '+name+' ('+account+')'));
    const check = h('button',{type:'button',class:'plain',onclick:async () => {
      if (!current() || check.disabled) return;
      check.disabled=true;
      feedback.textContent='Checking the connected X account…';
      try {
        const info=await board.send('/provider-draft','POST',{action:'inspect',item_id:item.id,ad_connection_id,account});
        if (!current()) return;
        for (const [key,value] of Object.entries(info.values)) if (key !== 'account') inputs[key].value=value;
        feedback.textContent=info.issues.join(' ') || 'Check the account, funding source, author and dates below.';
      } catch (error) { feedback.textContent=error.message; }
      finally { check.disabled=false; }
    }},'Check X account and fill IDs');
    fields.prepend(check);
  }
  let proposal, single=false;
  const amount=spendSummary({...item.spend,schedule:null});
  const hosted=board.providerDrafts.hosted;
  const platform = board.spec?.(item)?.platform || (x ? 'X' : item.placement.split('_')[0]);
  const requestOptions = (account='') => board.send('/provider-draft','POST',
    {action:'options',item_id:item.id,...(account ? {account} : {})});
  function choose(key, rows) {
    const select = h('select',{'aria-label':key==='group'?'Campaign group':'Ad account'},
      h('option',{value:''},'Choose '+(key==='group'?'a group':'an account')),
      rows.map(row => h('option',{value:row.id,disabled:!!row.currency && row.currency!==item.spend.currency},
        [row.name,row.id,row.currency].filter(Boolean).join(' · '))));
    inputs[key].parentNode.firstChild.textContent = key==='group'?'Campaign group':'Ad account';
    inputs[key].replaceWith(select);
    inputs[key]=select;
    if (rows.length===1 && !select.options[1].disabled) select.value=rows[0].id;
    return select;
  }
  function completed(result) {
    fields.remove();
    controls.replaceChildren();
    button.remove();
    if(result.active && item.placement==='linkedin_post'){
      const label=result.serving===true?'Live':({
        PENDING:'In LinkedIn review', IN_REVIEW:'In LinkedIn review', UNDER_REVIEW:'In LinkedIn review',
        PAUSED:'Paused', REJECTED:'LinkedIn rejected the ad', UNKNOWN:'Check delivery status'
      })[result.status] || 'Enabled · delivery not yet confirmed';
      root.querySelector('strong').textContent=label;
      feedback.textContent='LinkedIn campaign '+result.campaign;
      const approval=root.closest('.decision')?.querySelector('.good');
      if(approval) approval.textContent='Creative approved';
      board.deliveryStatus ??= new Map();
      board.deliveryStatus.set(item.id,label);
      const badge=board.grid?.querySelector('[data-delivery-id="'+CSS.escape(item.id)+'"]');
      if (badge) badge.textContent=label;
    } else feedback.textContent=result.active ? platform+' confirmed activation'+(result.campaign?' · '+result.campaign:'')+(result.status?' · '+result.status:'') :
      'Paused. This connection has not confirmed activation.';
    root.append(h('a',{href:'/performance'},'View ad performance'));
  }
  async function load() {
    if (!current() || x) return;
    fields.hidden=true;
    button.disabled=true;
    feedback.textContent='Loading connected accounts…';
    try {
      const data=await requestOptions();
      if (!current()) return;
      if (data.done) return completed(data);
      single=data.inputs?.paid_launch ?? data.paid_launch ?? false;
      if (single) button.textContent=hosted?'Launch ad':'Launch campaign · '+amount;
      if (single && hosted && data.pending_paid) {
        const review=await board.send('/provider-draft','POST',{...data.inputs,action:'prepare'});
        if (!current()) return;
        if (review.done) return completed(review);
        if (review.step!=='prepare_paid_campaign' || !review.review) throw Error('Reload to check the current launch settings.');
        return signedReview(review);
      }
      if (data.inputs) {
        for (const [key,input] of Object.entries(inputs)) {
          if (key==='cap') input.value=data.inputs.daily_cap_minor/100;
          else if (input.type!=='datetime-local') input.value=data.inputs[key]||'';
          input.disabled=true;
        }
        fields.hidden=false;
        button.disabled=false;
        feedback.textContent=single?'Review the budget and confirm spending once.':data.staged?'Paused and ready for launch review.':'Resume your reviewed setup.';
        if (!single) button.textContent=data.staged?'Review paid launch':'Resume setup';
        return;
      }
      if (!data.accounts.length) throw new Error('No connected ad accounts found.');
      const eligible = data.accounts.filter(row=>!row.currency || row.currency===item.spend.currency);
      if (!eligible.length) {
        const currencies = [...new Set(data.accounts.map(row=>row.currency))].join(', ');
        const edit = h('button',{type:'button',class:'plain',onclick:()=>{
          const section=board.panel.querySelector('[data-section="Budget & schedule"]');
          const settings=section.closest('.review-settings');
          if (settings) settings.open=true;
          section.open=true;
          const currency=section.querySelector('[aria-label="Currency"]');
          currency.scrollIntoView({block:'center'});
          currency.focus();
        }},'Edit budget currency');
        feedback.textContent='No connected '+platform+' account bills in '+item.spend.currency+
          '. Available currencies include '+currencies+'. Changing currency keeps the amount and requires a new approval.';
        controls.replaceChildren(edit,h('a',{href:'/connectors'},'Check connections'));
        return;
      }
      const select=choose('account',data.accounts);
      if (inputs.group) choose('group',[]);
      fields.hidden=false;
      const change=async()=>{
        const account=select.value;
        button.disabled=true;
        if (inputs.group && data.launch_available!==false) choose('group',[]);
        if (!account) { feedback.textContent='Choose a connected account in '+item.spend.currency+'.'; return; }
        if (data.launch_available === false) {
          if (inputs.group) inputs.group.parentNode?.remove();
          feedback.textContent='Your hosted DF service needs the launch update. Your approved settings are saved.';
          button.textContent='Launch update required';
          return;
        }
        if (inputs.group) {
          feedback.textContent='Loading campaign groups…';
          const result=await requestOptions(account);
          if (!current() || select.value!==account) return;
          const group=choose('group',result.groups);
          group.onchange=()=>{button.disabled=!group.value || data.launch_available===false;};
          if (!group.value) { feedback.textContent=result.groups.length?'Choose a campaign group.':'No active campaign groups found.'; return; }
        }
        feedback.textContent=single ? (hosted?'':'Spending can begin after platform review.') : 'Preparing a draft does not start spending.';
        button.disabled=false;
      };
      select.onchange=()=>change().catch(failed);
      await change();
    } catch(error) { failed(error); }
  }
  function failed(error) {
    feedback.replaceChildren(error.message+' ',h('a',{href:'/connectors'},'Check connections'),
      h('button',{class:'plain',type:'button',onclick:load},'Retry'));
  }
  root.addEventListener('review',load);
  const button = h('button',{type:'button',class:'solid',onclick:run},'Prepare platform draft');
  async function launchApproved(review) {
    if (!current()) return;
    button.disabled=true;
    controls.replaceChildren();
    feedback.textContent='Submitting to '+platform+'…';
    const result=await board.send('/provider-draft','POST',{...review.inputs,token:review.token,action:'launch'});
    if(current()) completed(result);
  }
  function signedReview(review, prepared=false) {
    fields.remove();
    button.remove();
    const launch=h('button',{type:'button',class:'solid',onclick:()=>check(true)},'Launch ad');
    const send=h('button',{type:'button',class:'solid',onclick:()=>verify(false)},'Send code');
    const input=h('input',{type:'text',inputmode:'numeric',autocomplete:'one-time-code',
      maxlength:8,pattern:'[0-9]{8}',required:true,'aria-label':'Email code',placeholder:'8-digit code'});
    const approve=h('button',{type:'submit',class:'solid'},'Authorize spending');
    const form=h('form',{class:'launch-handoff',onsubmit:event=>{
      event.preventDefault();
      verify(true);
    }});
    const summary=h('div',{},h('strong',{},amount),
      h('p',{},platform+' account '+review.inputs.account));
    async function verify(submit) {
      if (!valid() || waiting) return;
      waiting=true;
      edit.disabled=send.disabled=approve.disabled=true;
      feedback.textContent=submit?'Verifying…':'Sending code…';
      const code=input.value;
      input.value='';
      try {
        const result=await board.send('/provider-draft','POST',{
          ...review.inputs,token:review.token,...(submit?{action:'confirm_spend',code}:{action:'send_code'})
        });
        if (!valid()) return;
        if (result.done) return completed(result);
        if (result.authorized) {
          launch.disabled=false;
          launch.textContent='Launch ad';
          controls.replaceChildren(launch,edit);
          feedback.textContent='Spending authorized. The ad hasn’t launched.';
          launch.focus({preventScroll:true});
        } else if (result.sent && !submit) {
          send.textContent='Send another code';
          send.className='plain';
          form.replaceChildren(summary,h('label',{class:'field'},'Email code',input),approve,send);
          feedback.textContent='Check your Telos email. The code expires in 5 minutes.';
          input.focus();
        } else throw Error('Could not verify spending approval.');
      } catch(error) {
        if (valid()) feedback.textContent=error.message;
      } finally {
        waiting=false;
        edit.disabled=send.disabled=approve.disabled=false;
      }
    }
    let editing=false;
    const edit=h('button',{type:'button',class:'plain',onclick:async()=>{
      if (!current() || editing) return;
      editing=true;
      edit.disabled=true;
      launch.disabled=true;
      send.disabled=approve.disabled=true;
      feedback.textContent='Returning to campaign settings…';
      try {
        const result=await board.send('/provider-draft','POST',{
          action:'edit_review',item_id:item.id,token:review.token
        });
        if (!result.detached) throw Error('Could not end the review. Reload the campaign.');
      } catch(error) {
        if (!current()) return;
        feedback.textContent=error.message;
        edit.disabled=false;
        editing=false;
        launch.disabled=false;
        send.disabled=approve.disabled=false;
        waiting=false;
        return;
      }
      if (!current()) return;
      board.renderPanel();
      const settings=board.panel.querySelector('.review-settings');
      if (settings) settings.open=true;
      const first=board.panel.querySelector('.editor-section > summary');
      first?.focus({preventScroll:true});
      board.panel.scrollTop=0;
      board.say('Review closed. You can change campaign settings or choose another account.');
    }},'Edit campaign');
    controls.replaceChildren(launch,edit);
    root.classList.add('signed-review');
    feedback.textContent='';
    tracking.hidden=review.tracking==='verified';
    let waiting=false;
    const valid=()=>!editing && current() && edit.isConnected;
    function confirm() {
      form.replaceChildren(summary,h('p',{},'Verify this budget with a code sent to your Telos email.'),send);
      controls.replaceChildren(form,edit);
      send.focus({preventScroll:true});
    }
    async function check(interactive=false) {
      if (!valid() || waiting) return;
      waiting=true;
      if (interactive) {
        launch.disabled=true;
        launch.textContent='Checking approval…';
        feedback.textContent='';
      }
      try {
        const fresh=await board.send('/provider-draft','POST',{...review.inputs,token:review.token,action:'authorization'});
        if (!valid()) return;
        if(fresh.done) return completed(fresh);
        if(fresh.review!==review.review || fresh.step!==review.step) throw Error('Settings changed. Reload to review the current campaign.');
        if(!fresh.authorized) {
          waiting=false;
          if (interactive) confirm();
          return;
        }
        edit.disabled=true;
        await launchApproved(review);
      } catch(error) {
        if(editing || !current()) return;
        feedback.textContent=error.message;
        waiting=false;
        launch.disabled=false;
        launch.textContent='Launch ad';
      }
    }
    if (review.authorized) feedback.textContent='Spending authorized. The ad hasn’t launched.';
    else if (prepared) confirm();
  }
  async function run() {
    if (!current() || button.disabled) return;
    button.disabled=true;
    feedback.textContent='Checking settings…';
    try {
      const request = proposal ? {...proposal.inputs,token:proposal.token,action:['enable_reviewed_campaign','launch_x_website_campaign'].includes(proposal.step)?'launch':'submit'} : {item_id:item.id,action:'prepare',review_launch:true};
      if (!proposal && x) request.ad_connection_id=item.x_account.ad_connection_id;
      if (!proposal) for (const [key,input] of Object.entries(inputs)) {
        const value = input.value.trim();
        if (key==='cap') {
          if (!/^\d+(\.\d{1,2})?$/.test(value)) throw new Error('Enter a daily cap with up to two decimal places.');
          request.daily_cap_minor=Math.round(Number(value)*100);
        } else request[key]=value && input.type==='datetime-local' ? new Date(value).toISOString() : value;
      }
      if(single) request.paid_launch=true;
      const result=await board.send('/provider-draft','POST',request);
      if (current() && single && !result.done) {
        if(result.step!=='prepare_paid_campaign') throw Error('The campaign needs a new launch review.');
        if(hosted) {
          if(!result.review) throw Error('Signed review unavailable.');
          return signedReview(result,true);
        }
        return await launchApproved(result);
      }
      if (!current()) return;
      fields.remove();
      controls.replaceChildren();
      if (result.done) {
        return completed(result);
      }
      if (proposal) {
        proposal=null;
        if (result.staged) {
          feedback.textContent='Campaign created and paused. No spend yet.';
          button.textContent='Review paid launch';
          return;
        }
        feedback.textContent=x?'X draft created. No spending yet. Review the launch details next.':'Step confirmed. Continue to finish setup.';
        button.textContent=x?'Review X launch':'Prepare next step';
        return;
      }
      proposal=result;
      const launch=result.step==='launch_x_website_campaign';
      if (launch) {
        const {plan,line,resources}=result.preview.arguments;
        controls.append(h('strong',{},'Launch X campaign '+resources.campaign_id+' · '+spendSummary(plan.spend)),
          h('p',{},'Account '+plan.account+' · funding '+plan.funding+' · website clicks · automatic bids · standard pacing'),
          h('p',{},'Daily limit '+spendSummary({currency:plan.spend.currency,period:'daily',amount_minor:line.daily_budget_amount_local_micro/10000})+
            (plan.spend.period==='daily'?' · no total cap':'')),
          h('p',{},plan.start+' → '+(plan.end || 'until paused')+' · '+audienceText(item)),
          h('p',{},plan.post),h('p',{},plan.headline+' · '+plan.destination_url));
      }
      if (result.tracking!=='verified') controls.append(h('p',{},'Attribution unverified. Check conversion tracking before launch.'));
      const paid=result.step==='enable_reviewed_campaign';
      controls.append(h('strong',{},paid?'Confirm paid launch':result.step==='prepare_ad'?'Ready for submission':result.step.replaceAll('_',' ')),
        h('p',{},platform+' · Account '+result.inputs.account),
        h('details',{},h('summary',{},'Review exact settings'),
          h('pre',{style:{'white-space':'pre-wrap','overflow-wrap':'anywhere','font-size':'12px'}},JSON.stringify(result.preview,null,2))));
      if (result.review) controls.append(h('a',{href:result.review,target:'_blank',rel:'noopener noreferrer'},'Approve in Distribution Factory ↗'));
      feedback.textContent=item.placement==='linkedin_post'?'Submits the ad for review under a paused campaign.':'This step won’t start spending.';
      button.textContent=result.review?'Submit approved step':'Approve and submit step';
      if (paid) {
        feedback.textContent='This enables paid delivery on the approved schedule. The platform may still review the ad.';
        button.textContent='Launch on '+platform+' · '+spendSummary({...item.spend,schedule:null});
      } else if (launch) {
        feedback.textContent='After Telos approval, confirming here activates the ad group and campaign. Spending can begin on schedule.';
        button.textContent='Confirm launch on X · '+spendSummary(item.spend);
      } else if (x) button.textContent='Create approved X draft';
    } catch(error) {
      if (error.changed) return board.reload('Review the updated campaign.');
      feedback.textContent=error.message;
    } finally { button.disabled=false; }
  }
  const row=(label,value)=>h('div',{},h('dt',{},label),h('dd',{},value));
  const disclosure=(title,content,style)=>h('details',{class:style},
    h('summary',{},title,icon('open')),content);
  const audience=reviewAudience(item).map(([label,value])=>{
    if (!Array.isArray(value)) return row(label,value);
    if (label==='Company sizes') return row(label,value.join(' · '));
    const list=h('ul',{},value.map(entry=>h('li',{},entry)));
    return row(label,value.length>4 ? disclosure('View all '+value.length+' '+label.toLowerCase(),list,'review-more') : list);
  });
  const tracking=row('Conversion tracking','Unverified');
  tracking.hidden=true;
  const destination=board.data.landing?.links?.[item.id] || board.data.board.destination_url;
  let address=destination;
  if (destination && /^https?:\/\//i.test(destination) && URL.canParse(destination)) {
    const url=new URL(destination);
    address=h('div',{},h('a',{href:url.href,target:'_blank',rel:'noopener noreferrer'},url.host+' ↗'),
      disclosure('Full URL',h('p',{},destination),'review-more'));
  }
  root.append(placementPlan(item.spend),
    disclosure('Audience and destination',h('dl',{},audience,
      destination && row('Destination',address),tracking),'review-details'),
    fields,controls,feedback,button);
  return root;
}
