/* Compare only the contract and rule opened during this episode. */
(function (root) {
  'use strict';

  function read(report, rule, consumer, binding, action) {
    const dependency = rule.links.find(link => link.component === consumer.component);
    const scope = action ? Object.keys(binding.candidates).find(key => binding.candidates[key] === action.component) : null;
    return {
      rule: rule.component, record: consumer.component, consumer: consumer.consumer,
      inherits: dependency.effective_rule === rule.component,
      request: consumer.requested_days, expected: consumer.expected, target: report.expected, scope
    };
  }

  function explain(item, system) {
    const fact = system + ' requires ' + item.expected + ' days for a ' + item.request + '-day request.';
    if (!item.inherits) return fact + ' This consumer has its own override, so its contract cannot establish the impact on the inheritor.';
    if (item.scope === null) return fact;
    const reason = item.expected === item.target
      ? 'That matches the target, so both observed contracts support a shared fix here.'
      : 'A shared fix would change its required result, so the target needs a local override.';
    return fact + ' ' + reason;
  }

  const api = {read, explain};
  root.ConsumerContract = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof window === 'undefined' ? globalThis : window);
