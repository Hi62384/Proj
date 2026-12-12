import unittest
from portfolio_manager.adaptive_plan import validate_plan, plans_for, PHASES
from business_portfolio.tools.income_models import SERVICE, INVESTMENT, PRODUCT

def fixture():
    local = lambda title, output, inputs=[]: dict(kind='local', title=title, criteria=['Verify actual contents'],
                                                  outputs=[output], inputs=inputs, tests=[])
    return dict(scope='external', reason='A service is delivered through an actual provider.',
                phases={PHASES[0]: [local('Prepare service', 'deliverables/sample.md')],
                        PHASES[1]: [dict(kind='delivery', title='Deliver service', criteria=['Submission accepted'],
                                        inputs=['deliverables/sample.md'], target=dict(
                                        mode='account', platform='Example',host='example.org',criteria='Delivery accepted'))],
                        PHASES[2]: [local('Initial review', 'deliverables/review.md', ['deliverables/sample.md'])]})

class AdaptivePlanTests(unittest.TestCase):
    def test_preserves_explicit_service_milestones(self):
        plan = fixture()
        result = validate_plan(plan, SERVICE)
        self.assertEqual(result, plan)
        plans = plans_for(dict(niche_path='paid-work/remote-employment', phase_plan=plan), PHASES[0], 'a'*64)
        self.assertEqual(plans[0]['id'], 'adaptive-2-01')
        self.assertEqual(plans[0]['verification']['spec']['outputs'], ['deliverables/sample.md'])

    def test_refuses_missing_external_delivery_and_untrusted_paths(self):
        plan = fixture()
        plan['phases'][PHASES[1]] = [dict(kind='local',title='Only a draft',criteria=['Check'],
                                         outputs=['deliverables/draft.md'],inputs=[],tests=[])]
        with self.assertRaisesRegex(ValueError,'external execution'):
            validate_plan(plan,SERVICE)
        plan = fixture()
        plan['phases'][PHASES[0]][0]['outputs'] = ['deliverables/../protected.txt']
        with self.assertRaises(ValueError):
            validate_plan(plan,SERVICE)

    def test_investment_and_product_do_not_fake_public_or_local_execution(self):
        plan = fixture()
        plan['phases'][PHASES[1]][0]['target']['mode'] = 'public'
        with self.assertRaisesRegex(ValueError,'Financial transactions'):
            validate_plan(plan,INVESTMENT)
        with self.assertRaisesRegex(ValueError,'marketing placements'):
            validate_plan(plan,PRODUCT)

    def test_executable_deliverable_requires_tests(self):
        plan = fixture()
        for extension in ('py', 'ts', 'go', 'cs'):
            plan['phases'][PHASES[0]][0]['outputs']=['deliverables/app.' + extension]
            with self.assertRaisesRegex(ValueError,'executable tests'):
                validate_plan(plan,SERVICE)
