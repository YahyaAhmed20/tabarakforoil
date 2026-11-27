from django import forms
from django.db.models import Sum
# ✅ تم تصحيح مسار الاستيراد ليشير إلى تطبيق inventory
from inventory.models import Category, Unit 
from .models import PurchaseInvoice, PurchaseItem, SupplierPayment


class PurchaseInvoiceForm(forms.ModelForm):
    class Meta:
        model = PurchaseInvoice
        fields = ['supplier', 'invoice_number', 'date', 'paid_amount', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select'}),
            'invoice_number': forms.TextInput(attrs={'class': 'form-control'}),
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'paid_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class PurchaseItemForm(forms.ModelForm):
    # حقول إضافية لإنشاء منتج جديد أثناء إدخال الفاتورة (On-the-Fly)
    new_product_name = forms.CharField(
        max_length=200, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'اسم المنتج الجديد'})
    )
    new_product_sku = forms.CharField(
        max_length=50, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'كود الصنف'})
    )
    new_product_category = forms.ModelChoiceField(
        queryset=Category.objects.none(), required=False,
        empty_label="اختر التصنيف",
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    new_product_unit = forms.ModelChoiceField(
        queryset=Unit.objects.none(), required=False,
        empty_label="اختر الوحدة",
        widget=forms.Select(attrs={'class': 'form-select'})
    )

    class Meta:
        model = PurchaseItem
        fields = ['product', 'quantity', 'unit', 'unit_price']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select product-select'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control qty-input', 'step': '0.0001'}),
            'unit': forms.Select(attrs={'class': 'form-select unit-select'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control price-input', 'step': '0.01'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # تحميل التصنيفات والوحدات لاستخدامها عند إنشاء منتج جديد
        self.fields['new_product_category'].queryset = Category.objects.order_by('level', 'name')
        self.fields['new_product_unit'].queryset = Unit.objects.all()
        
        # جعل حقل المنتج غير مطلوب للسماح بإدخال منتج جديد
        self.fields['product'].required = False
        self.fields['product'].empty_label = "-- اختر منتجاً موجوداً أو أدخل جديداً --"

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get('product')
        new_name = (cleaned_data.get('new_product_name') or '').strip()

        # التحقق: يجب أن يكون هناك منتج موجود OR اسم منتج جديد
        if not product and not new_name:
            raise forms.ValidationError(
                "يجب اختيار منتج موجود أو إدخال بيانات منتج جديد (الاسم مطلوب)."
            )

        # إذا تم اختيار منتج موجود وتجاهل حقول المنتج الجديد لتجنب التضارب
        if product:
            cleaned_data['new_product_name'] = ''
            cleaned_data['new_product_sku'] = ''
            cleaned_data['new_product_category'] = None
            cleaned_data['new_product_unit'] = None

        return cleaned_data


class SupplierPaymentForm(forms.ModelForm):
    class Meta:
        model = SupplierPayment
        fields = ['supplier', 'invoice', 'amount', 'date', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select', 'id': 'payment-supplier'}),
            'invoice': forms.Select(attrs={'class': 'form-select', 'id': 'payment-invoice'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        self.fields['invoice'].required = False
        self.fields['invoice'].empty_label = "دفعة عامة (غير مرتبطة بفاتورة)"
        
        supplier_id = None
        invoice_id = None
        
        # تحديد المورد والفاتورة من مصادر متعددة (POST, GET, Instance)
        if self.data.get('supplier'):
            supplier_id = self.data.get('supplier')
        elif kwargs.get('initial', {}).get('supplier'):
            supplier_id = kwargs.get('initial', {}).get('supplier')
        elif self.instance and self.instance.pk and self.instance.supplier_id:
            supplier_id = self.instance.supplier_id
            
        if self.data.get('invoice'):
            invoice_id = self.data.get('invoice')
        elif kwargs.get('initial', {}).get('invoice'):
            invoice_id = kwargs.get('initial', {}).get('invoice')
        elif self.instance and self.instance.pk and self.instance.invoice_id:
            invoice_id = self.instance.invoice_id
            
        if supplier_id:
            invoices_qs = PurchaseInvoice.objects.filter(supplier_id=supplier_id, is_active=True)
            choices = [('', "اختر فاتورة للسداد")]
            
            for inv in invoices_qs:
                paid_total = inv.payments.aggregate(total=Sum('amount'))['total'] or 0
                remaining = inv.total_amount - paid_total
                
                if remaining > 0:
                    label = f"{inv.invoice_number} | المتبقي: {remaining:.2f} ج.م"
                    choices.append((inv.pk, label))
                    
            self.fields['invoice'].choices = choices
            self.fields['supplier'].initial = supplier_id
            
            if invoice_id:
                self.fields['invoice'].initial = invoice_id
        else:
            self.fields['invoice'].choices = [('', "اختر مورداً أولاً")]