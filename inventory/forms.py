from django import forms
from .models import Category, Unit, Product, Supplier


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'parent']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'parent': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # استبعاد التصنيف الحالي وأبنائه لمنع التكرار الدوري
        exclude_ids = [self.instance.pk] if self.instance.pk else []
        if self.instance.pk:
            children = Category.objects.filter(parent=self.instance).values_list('pk', flat=True)
            exclude_ids.extend(children)
            
        qs = Category.objects.exclude(pk__in=exclude_ids).order_by('level', 'name')
        choices = [('', '-- تصنيف رئيسي --')]
        for cat in qs:
            indent = "— " * cat.level
            choices.append((cat.pk, f"{indent}{cat.name}"))
            
        self.fields['parent'].choices = choices


class UnitForm(forms.ModelForm):
    class Meta:
        model = Unit
        fields = ['name', 'conversion_factor']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'conversion_factor': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        # تم إزالة 'image' لأننا نستخدم صوراً تلقائية ديناميكية
        fields = ['sku', 'name', 'category', 'base_unit', 'sale_price', 'cost_price', 'alert_threshold']
        widgets = {
            'sku': forms.TextInput(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'base_unit': forms.Select(attrs={'class': 'form-select'}),
            'sale_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'cost_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'alert_threshold': forms.NumberInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # عرض التصنيفات بشكل هرمي في فورم المنتج أيضاً
        qs = Category.objects.order_by('level', 'name')
        choices = [('', '-- اختر التصنيف --')]
        for cat in qs:
            indent = "— " * cat.level
            choices.append((cat.pk, f"{indent}{cat.name}"))
        self.fields['category'].choices = choices


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ['name', 'phone', 'address', 'notes']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }