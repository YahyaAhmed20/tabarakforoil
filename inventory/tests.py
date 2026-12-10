from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from .models import Category, Unit, Product
import base64

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')

User = get_user_model()

class ProductImageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username='u', password='p', email='u@x.com')
        from django.contrib.auth.models import Permission
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=['add_product','change_product','view_product']))
        self.client.force_login(self.user)
        self.cat = Category.objects.create(name='Cat', created_by=self.user, updated_by=self.user)
        self.unit = Unit.objects.create(name='pcs', symbol='pc', created_by=self.user, updated_by=self.user)

    def test_create_with_image(self):
        img = SimpleUploadedFile('a.png', PNG, content_type='image/png')
        self.client.post('/inventory/products/add/', {
            'sku':'S1','name':'P1','category':self.cat.id,'base_unit':self.unit.id,
            'sale_price':'10','cost_price':'5','alert_threshold':'1','image':img
        })
        p = Product.objects.get(sku='S1')
        self.assertTrue(bool(p.image))

    def test_create_without_image(self):
        self.client.post('/inventory/products/add/', {
            'sku':'S2','name':'P2','category':self.cat.id,'base_unit':self.unit.id,
            'sale_price':'10','cost_price':'5','alert_threshold':'1'
        })
        p = Product.objects.get(sku='S2')
        self.assertFalse(bool(p.image))

    def test_preserve_image_on_update(self):
        img = SimpleUploadedFile('a.png', PNG, content_type='image/png')
        p = Product.objects.create(sku='S3',name='P3',category=self.cat,base_unit=self.unit,sale_price=10,cost_price=5,created_by=self.user,updated_by=self.user,image=img)
        old = p.image.name
        self.client.post('/inventory/products/%d/edit/' % p.id, {
            'sku':'S3','name':'P3x','category':self.cat.id,'base_unit':self.unit.id,
            'sale_price':'10','cost_price':'5','alert_threshold':'1'
        })
        p.refresh_from_db()
        self.assertEqual(p.image.name, old)

    def test_remove_image(self):
        img = SimpleUploadedFile('a.png', PNG, content_type='image/png')
        p = Product.objects.create(sku='S4',name='P4',category=self.cat,base_unit=self.unit,sale_price=10,cost_price=5,created_by=self.user,updated_by=self.user,image=img)
        self.client.post('/inventory/products/%d/edit/' % p.id, {
            'sku':'S4','name':'P4','category':self.cat.id,'base_unit':self.unit.id,
            'sale_price':'10','cost_price':'5','alert_threshold':'1','image-clear':'on'
        })
        p.refresh_from_db()
        self.assertFalse(bool(p.image))
