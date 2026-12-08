const editor = document.querySelector('#level-editor');
const activityList = document.querySelector('#activity-editor');
const addActivity = document.querySelector('#add-activity');
const newActivityType = document.querySelector('#new-activity-type');
const publish = document.querySelector('#publish-level');
const readData = id => JSON.parse(document.getElementById(id).textContent);
const types = readData('activity-types');
const samples = readData('sample-options');
const savedActivities = readData('editor-state');
const activities = Array.isArray(savedActivities) ? savedActivities.filter(row => row && types.some(type => type.kind === row.kind)).map(row => ({
  kind: row.kind,
  prompt: typeof row.prompt === 'string' ? row.prompt : '',
  sample_ids: Array.isArray(row.sample_ids) ? row.sample_ids : [],
})) : [];

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action, className = 'button button--secondary button--small') {
  const node = element('button', text, className);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

function pictureControl(activity, index) {
  const field = element('div', '', 'editor-picture');
  const label = element('label', activity.kind === 'variation' && index < 2
    ? ['Reference picture', 'Matching picture'][index] : `Picture ${index + 1}`);
  const select = element('select', '', 'select');
  select.add(new Option(samples.length ? 'Choose an Appendix picture' : 'No Appendix pictures yet', ''));
  select.disabled = !samples.length;
  for (const sample of samples) {
    select.add(new Option(`${sample.label} (#${sample.id})`, sample.id));
  }
  select.value = activity.sample_ids[index] || '';
  const image = element('img', '', 'editor-thumbnail');
  image.alt = '';
  const update = () => {
    activity.sample_ids[index] = select.value ? Number(select.value) : null;
    const sample = samples.find(picture => picture.id === activity.sample_ids[index]);
    image.hidden = !sample;
    if (sample) image.src = sample.image;
    else image.removeAttribute('src');
  };
  select.addEventListener('change', update);
  update();
  label.append(select);
  field.append(label, image);
  return field;
}

function renderActivities(focusIndex) {
  activityList.replaceChildren();
  const selectors = [];
  activities.forEach((activity, index) => {
    const type = types.find(option => option.kind === activity.kind);
    const card = element('fieldset', '', 'editor-activity');
    card.append(element('legend', `Activity ${index + 1}`));
    const typeLabel = element('label', 'Activity type', 'editor-label');
    const select = element('select', '', 'select');
    for (const option of types) select.add(new Option(option.label, option.kind));
    select.value = activity.kind;
    select.addEventListener('change', () => {
      activity.kind = select.value;
      const nextType = types.find(option => option.kind === activity.kind);
      activity.sample_ids = activity.sample_ids.slice(0, nextType.max);
      renderActivities(index);
    });
    selectors.push(select);
    typeLabel.append(select);
    card.append(typeLabel, element('p', type.hint, 'lesson-muted'));
    const promptLabels = { sentence: 'Phrase to build', imitate: 'Sign description' };
    const promptLabel = element('label', promptLabels[activity.kind] || 'Extra instruction (optional)', 'editor-label');
    const prompt = element(activity.kind === 'imitate' ? 'textarea' : 'input', '', 'input');
    if (activity.kind === 'imitate') prompt.rows = 3;
    prompt.value = activity.prompt;
    prompt.maxLength = 240;
    prompt.addEventListener('input', () => { activity.prompt = prompt.value; });
    promptLabel.append(prompt);
    card.append(promptLabel);
    while (activity.sample_ids.length < type.min) activity.sample_ids.push(null);
    const pictures = element('div', '', 'editor-pictures');
    activity.sample_ids.forEach((id, pictureIndex) => {
      const field = pictureControl(activity, pictureIndex);
      if (pictureIndex >= type.min) {
        field.append(button('Remove picture', () => {
          activity.sample_ids.splice(pictureIndex, 1);
          renderActivities(index);
        }));
      }
      pictures.append(field);
    });
    card.append(pictures);
    const actions = element('div', '', 'lesson-actions');
    if (activity.sample_ids.length < type.max) {
      actions.append(button('Add picture', () => {
        activity.sample_ids.push(null);
        renderActivities();
        const newPicture = activityList.children[index].querySelector('.editor-picture:last-child');
        newPicture.querySelector(samples.length ? 'select' : 'button').focus();
      }));
    }
    const move = target => {
      [activities[index], activities[target]] = [activities[target], activities[index]];
      renderActivities(target);
    };
    if (index > 0) actions.append(button('Move up', () => move(index - 1)));
    if (index < activities.length - 1) actions.append(button('Move down', () => move(index + 1)));
    actions.append(button('Remove activity', () => {
      activities.splice(index, 1);
      renderActivities(Math.min(index, activities.length - 1));
      if (!activities.length) addActivity?.focus();
    }));
    card.append(actions);
    activityList.append(card);
  });
  if (addActivity) addActivity.disabled = activities.length >= 20;
  publish.disabled = !activities.length;
  selectors[focusIndex]?.focus();
}

addActivity?.addEventListener('click', () => {
  activities.push({ kind: newActivityType.value, prompt: '', sample_ids: [] });
  renderActivities(activities.length - 1);
});
editor.addEventListener('submit', () => {
  document.querySelector('#activity-data').value = JSON.stringify(activities);
});
renderActivities();
