import json

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSalesmanSync(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.settings = cls.env['oc.connector.settings'].get_singleton()
        cls.settings.write({'role': 'enterprise', 'remote_url': 'http://remote.test', 'api_key': 'k'})
        cls.Queue = cls.env['oc.connector.queue'].sudo()
        cls.Employee = cls.env['hr.employee']
        cls.receiver = cls.env['oc.connector.mixin'].sudo()

    def _jobs(self, record):
        return self.Queue.search([('model', '=', record._name), ('res_id', '=', record.id)])

    def test_sent_from_enterprise_only(self):
        ali = self.Employee.create({'name': 'Ali Sync', 'work_email': 'ali@sync.test'})
        self.assertTrue(self._jobs(ali))
        self.assertEqual(set(ali._oc_employee_payload(ali)),
                         {'name', 'email', 'active', 'work_contact_remote_id'}, 'no private HR data')
        self.settings.role = 'community'
        self.assertFalse(self._jobs(self.Employee.create({'name': 'Local Sync'})))

    def test_received_without_duplicates(self):
        self.settings.role = 'community'
        Partner = self.env['res.partner']
        contact = Partner.create({'name': 'Ali Sync', 'email': 'ali@sync.test'})
        data = {'name': 'Ali Sync', 'email': 'ali@sync.test', 'active': True, 'work_contact_remote_id': 0}
        result = self.receiver._oc_receive_hr_employee('create', dict(data), 8801)
        ali = self.Employee.browse(result['local_id'])
        self.assertEqual((ali.name, ali.work_contact_id), ('Ali Sync', contact))
        self.assertEqual(Partner.search_count([('name', '=', 'Ali Sync')]), 1)
        # Renamed, then archived: still the same employee.
        data.update(name='Ali Renamed', active=False)
        again = self.receiver._oc_receive_hr_employee('write', dict(data), 8801)
        self.assertEqual(again['local_id'], ali.id)
        self.assertEqual((ali.name, ali.active), ('Ali Renamed', False))

    def test_order_carries_salesman(self):
        self.settings.role = 'community'
        ali, sara = self.Employee.create([{'name': 'Ali Sync'}, {'name': 'Sara Sync'}])
        product = self.env['product.product'].create({'name': 'Salesman Sync Tile'})
        source = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Sync Customer'}).id,
            'salesman_employee_id': ali.id,
            'order_line': [(0, 0, {'product_id': product.id})]})

        def receive():
            payload = source._oc_order_payload(source)
            payload['source_reference'] = 'COMM-SM'
            json.dumps(payload)  # can really be sent, with and without a salesman
            if payload['salesman']:
                payload['salesman']['remote_id'] = 0  # as if never linked: found by name
            return self.env['sale.order'].browse(
                self.receiver._oc_receive_sale_order('write', payload, 8802)['local_id'])
        order = receive()
        self.assertEqual(order.salesman_employee_id, ali)
        source.salesman_employee_id = sara
        self.assertEqual(receive().salesman_employee_id, sara)
        source.salesman_employee_id = False
        self.assertEqual(receive().salesman_employee_id, sara, 'not cleared')
