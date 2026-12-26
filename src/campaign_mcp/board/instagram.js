import {h} from './dom.js';

export function instagramReview(board, item) {
  const box = h('section', {class:'ig-review', 'aria-label':'Instagram campaign'});
  const body = h('div', {class:'ig-body'});
  const status = h('div', {role:'status'});
  const button = (label, onclick, primary=false) => h('button', {type:'button', class:primary?'solid':'plain', onclick}, label);
  box.append(h('strong', {}, 'Instagram Feed'), body, status);
  let revision = board.data.revision;
  const send = (action, args={}) => board.send('/instagram','POST',{action,item_id:item.id,...args});
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  async function create(data, trigger) {
    if (board.busy || trigger.disabled) return;
    if (board.pending.size || board.data.revision !== revision) {
      status.textContent = 'Review your saved changes before continuing.';
      return;
    }
    trigger.disabled = true;
    board.busy = true;
    try {
      status.textContent = 'Saving your approval…';
      const consent = await send('begin', {plan:data.plan});
      revision = consent.board_revision;
      board.data.revision = revision;
      item.status = 'approved';
      const fixed = {intent:consent.intent, plan:consent.plan};
      let ref = data.revision, shown = '';
      const until = Date.now() + 29*60*1000;
      while (box.isConnected && board.data.revision === revision && !board.pending.size) {
        if (Date.now() > until) throw Error('Review timed out. Saved steps are preserved.');
        const next = await send('advance', {...fixed, revision:ref});
        if (next.waiting) {
          if (!box.isConnected || board.pending.size || board.data.revision !== revision) return;
          if (shown !== next.waiting) {
            const url = new URL(next.waiting);
            if (url.origin !== 'https://app.telosplatforms.com') throw Error('Unexpected review address.');
            shown = next.waiting;
            status.replaceChildren(h('p', {}, 'DF continues automatically after Telos confirms '+next.step+'.'),
              h('a', {href:url.href, target:'_blank', rel:'noopener noreferrer'}, 'Review '+next.step+' in Telos'));
          }
          ref = next.revision;
          await delay(4000);
          continue;
        }
        shown = '';
        if (next.verified) { ref=''; continue; }
        if (next.step === 'complete' && !next.uncertain) {
          render(next);
          status.textContent = next.staged
            ? 'Meta saved the campaign and carousel as unpublished drafts.'
            : 'Meta confirmed the campaign, ad set and ad are paused.';
          return;
        }
        ref = next.revision;
        status.textContent = 'Creating paused campaign · '+next.step+'…';
      }
    } catch (error) {
      status.textContent = error.message;
      trigger.disabled = false;
      // A retry must read the latest state, especially after an ambiguous write.
      if (box.isConnected) await refresh();
    } finally {
      board.busy = false;
    }
  }
  async function publish(data, trigger) {
    if (board.busy || trigger.disabled) return;
    if (board.pending.size || board.data.revision !== revision) {
      status.textContent = 'Review your saved changes before continuing.';
      return;
    }
    trigger.disabled = true;
    board.busy = true;
    try {
      status.textContent = 'Preparing the campaign for one Telos approval…';
      const ready = await send('prepare_publish', {plan:data.plan});
      const url = new URL(ready.review.review_url);
      if (url.origin !== 'https://app.telosplatforms.com') throw Error('Unexpected Telos review address.');
      const end = new Date(ready.end).toLocaleString(undefined, {
        year:'numeric', month:'short', day:'numeric', hour:'numeric', minute:'2-digit', timeZoneName:'short',
      });
      let waiting = false;
      const messages = {
        uploading: 'Verified carousel cards', creative_saved: 'Carousel saved in Meta',
        ad_staged: 'Ad staged in Meta', staging_paused: 'Setting draft delivery to Paused',
        verifying_publication: 'Checking paused status in Meta',
      };
      const until = Date.now() + 12 * 60 * 1000;
      while (box.isConnected && board.data.revision === revision && !board.pending.size && Date.now() < until) {
        const result = await send('publish', {plan:data.plan, revision:ready.review.revision});
        if (result.waiting) {
          if (!waiting) {
            status.replaceChildren(h('p',{},'Review the whole campaign once in Telos. DF continues automatically.'),
              h('a',{href:url.href,target:'_blank',rel:'noopener noreferrer'},'Approve paused publication in Telos'));
            waiting = true;
          }
        } else if (result.status === 'published_paused') {
          render({...data, published:result});
          status.textContent = 'Meta confirmed Paused on the campaign, ad set and carousel.';
          return;
        } else {
          status.textContent = result.status === 'uploading'
            ? 'Verified '+result.cards_verified+' of 5 carousel cards'
            : (messages[result.status] || 'Checking Meta progress');
        }
        await delay(result.waiting ? 4000 : 900);
      }
      status.textContent = 'Progress saved. Reopen the campaign to continue.';
    } catch (err) {
      status.textContent = err.message;
    } finally {
      board.busy = false;
      trigger.disabled = false;
    }
  }

  async function launch(data, trigger) {
    if (board.busy || trigger.disabled) return;
    if (board.pending.size || board.data.revision !== revision) {
      status.textContent = 'Review your saved changes before continuing.';
      return;
    }
    board.busy = trigger.disabled = true;
    try {
      status.textContent = 'Checking the budget, schedule and ad in Meta…';
      const ready = await send('prepare_launch', {plan:data.plan});
      if (ready.status === 'already_active') {
        const launched = {...ready, status:ready.delivery === 'active' ? 'delivering' : 'enabled'};
        render({...data, launched});
        status.textContent = 'Meta already has all three delivery settings enabled.';
        return;
      }
      const url = new URL(ready.review.review_url);
      if (url.origin !== 'https://app.telosplatforms.com') throw Error('Unexpected Telos review address.');
      const end = new Date(ready.end).toLocaleString(undefined, {
        year:'numeric', month:'short', day:'numeric', hour:'numeric', minute:'2-digit', timeZoneName:'short',
      });
      let waiting = false;
      const until = Date.now() + 12 * 60 * 1000;
      while (box.isConnected && board.data.revision === revision && !board.pending.size && Date.now() < until) {
        const result = await send('launch', {plan:data.plan, revision:ready.review.revision});
        if (result.status === 'awaiting_approval') {
          if (!waiting) {
            status.replaceChildren(h('p',{},'Lifetime budget '+ready.budget+' · Ends '+end),
              h('a',{href:url.href,target:'_blank',rel:'noopener noreferrer'},'Review & approve launch in Telos'));
            waiting = true;
          }
        } else if (result.status === 'delivering' || result.status === 'enabled') {
          render({...data, launched:result});
          status.textContent = result.status === 'delivering' ? 'Meta confirms delivery.' : 'Meta confirmed activation.';
          return;
        } else if (result.status === 'activation_unconfirmed') {
          status.textContent = 'Meta has not confirmed the last activation. Check delivery again before continuing.';
          return;
        } else {
          status.textContent = 'Verifying activation in Meta…';
        }
        await delay(result.status === 'awaiting_approval' ? 4000 : 1500);
      }
      status.textContent = 'Launch review saved. Reopen the campaign to check progress.';
    } catch (err) {
      status.textContent = err.message;
    } finally {
      board.busy = trigger.disabled = false;
    }
  }

  async function refresh() {
    try { render(await send('view')); }
    catch (err) {
      status.replaceChildren(h('p', {class:'problem'}, err.message));
      if (!body.childElementCount && item.status !== 'approved') {
        body.append(button('Approve creative only',()=>board.decide([item],'approved')));
      }
    }
  }
  function render(data) {
    const t = data.targeting;
    const countries = t.geo_locations.countries.map(c => ({US:'United States',CA:'Canada'}[c] || c)).join(', ');
    const row = (name,value) => h('div', {class:'ig-row'}, h('span',{},name),h('b',{},value));
    const amount = new Intl.NumberFormat('en-US',{style:'currency',currency:'CAD'}).format(data.budget/100);
    const controls = h('div', {class:'ig-controls'});
    body.replaceChildren(
      row('Campaign',data.campaign), row('Identity','@'+data.username), row('Connection',data.mode === 'telos' ? 'Telos' : 'Local Meta'), row('Account', data.account),
      row('Locations', countries),row('Age',t.age_max ? t.age_min+'–'+t.age_max : t.age_min+'+'),
      row('Audience', t.targeting_automation?.advantage_audience ? 'Advantage+' : 'Manual'),
      row('Goal','Landing page views'),row('Lifetime budget', amount+' over '+data.days+' days'),
      h('details',{},h('summary',{},'Targeting and destination'),h('pre',{},JSON.stringify(t,null,2)),h('p',{},data.url)),
      controls);
    if (data.start) controls.append(h('p',{},'Scheduled window if activated · '+new Date(data.start).toLocaleString()+' – '+new Date(data.end).toLocaleString()));
    for (const [key,id] of Object.entries(data.ids)) controls.append(row(key.replaceAll('_',' '),id));
    if (data.published) {
      controls.append(row('Ad ID', data.published.ad_id));
      if (data.launched?.status === 'delivering') {
        controls.append(h('p',{},'Delivering in Meta.'));
      } else {
        controls.append(h('p',{},data.launched
          ? 'Enabled in Meta. Delivery has not been confirmed.'
          : 'Published in Meta. Launch requires a separate approval.'));
        const submit = button(data.launched ? 'Check delivery' : 'Launch Instagram ad',
          () => launch(data, submit), true);
        controls.append(submit);
      }
      return;
    }
    if (data.publish_allowed) {
      controls.append(h('p',{},'Publish the existing campaign, ad set and five-card carousel as paused.'));
      const submit = button('Approve & publish paused', () => publish(data, submit), true);
      controls.append(submit);
      return;
    }
    if (data.uncertain && !data.verify) return controls.append('Submission unconfirmed. Check Meta before retrying. DF blocked duplicate creation.');
    if (data.step === 'complete' && !data.verify) return controls.append(data.staged
      ? 'Carousel saved as an unpublished Meta draft.'
      : 'Paused ad created. No activation requested.');
    if (data.staged) controls.append(h('p',{},'Meta saved this campaign as an unpublished draft. Continuing adds the carousel to that draft.'));
    if (!data.staged) controls.append(h('p',{},'DF checks delivery status after creation.'));
    if (!data.start) controls.append(h('p',{},'The proposed schedule starts 24 hours after setup.'));
    if (data.mode === 'telos') controls.append(h('p',{},'Review each required Telos confirmation here. DF checks automatically.'));
    const submit = button(data.staged ? 'Continue Instagram draft' : 'Approve & create paused campaign', ()=>create(data,submit), true);
    controls.append(submit);
  }
  refresh();
  return box;
}
