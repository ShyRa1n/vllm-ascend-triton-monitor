"""Offline checks for the meanings of review and owner indicators."""
import unittest
from pr_monitor import details, owner_rules
def connection(items):
    return {'nodes':items,'pageInfo':{'hasNextPage':False}}
class PRTests(unittest.TestCase):
    def test_owner_override_and_thread_reply(self):
        p={'number':1,'paths':['vllm_ascend/ops/triton/a.py','README.md']}
        rules=owner_rules('/vllm_ascend/ @general\n/vllm_ascend/ops/triton/ @alice @bob\n/README.md @docs')
        def comment(user):
            return {'author':{'login':user},'bodyText':'sample','url':'https://github.com/'}
        review=dict(comment('Alice'),state='APPROVED')
        thread={'id':'sample','isResolved':False,'comments':connection([comment('ShyRa1n'),comment('author')])}
        x={'commits':{'nodes':[{'commit':{'statusCheckRollup':{'state':'FAILURE'}}}]},'reviewDecision':'REVIEW_REQUIRED','reviewRequests':connection([{'requestedReviewer':{'login':'docs'}}]),'reviews':connection([review]),'reviewThreads':connection([thread])}
        details(p,x,rules)
        self.assertEqual(p['ci'],'FAILURE')
        self.assertEqual(p['requested'],['@docs'])
        self.assertEqual([g['anyOf'] for g in p['ownerGroups'] if not g['approved']],[('@docs',)])
        self.assertEqual(p['threads'][0]['comments'][-1]['user'],'author')
        self.assertTrue(p['reviewed'])
