"use strict";
// Match words and whole phrases, allowing hyphenation and regular English plurals.
function topicMatches(question, topics) {
  const words = s => s.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}#+]+/gu," ").trim();
  const content = " " + words([question.body, question.title, question.category, question.rules].join(" ")) + " ";
  return topics.filter(topic=>{
    const key = words(topic);
    if (!key) return false;
    if (content.includes(" "+key+" ")) return true;
    const forms = [];
    if (/(?:xes|ches|shes|sses|zes)$/.test(key)) forms.push(key.slice(0,-2));
    else if (/[^sui]s$/.test(key)) forms.push(key.slice(0,-1));
    else if (/(?:x|ch|sh|ss|z)$/.test(key)) forms.push(key+"es");
    else if (!key.endsWith("s")) forms.push(key+"s");
    return forms.some(form=>form && content.includes(" "+form+" "));
  });
}
if (typeof module !== "undefined") module.exports = topicMatches;
