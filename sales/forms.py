from django import forms
from .models import SaleInvoice, SaleItem, Shift, Customer


class ShiftForm(forms.ModelForm):
    class Meta:
        model = Shift
        fields = ['opening_cash']
        widgets = {
            'opening_cash': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }


class SaleInvoiceForm(forms.ModelForm):
    class Meta:
        model = SaleInvoice
        fields = ['payment_method', 'buyer_name', 'notes']
        widgets = {
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'buyer_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'اسم المشتري للمراجعة... (اختياري)',
            }),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class SaleItemForm(forms.ModelForm):
    class Meta:
        model = SaleItem
        fields = ['product', 'quantity', 'unit_price']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.0001'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ['name', 'phone', 'address']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }