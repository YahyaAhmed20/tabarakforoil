from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import ListView, CreateView, UpdateView, View, DetailView
from django.contrib import messages
from django.db import transaction
from django.db.models import Sum
from django.forms import inlineformset_factory

from .models import PurchaseInvoice, PurchaseItem, SupplierPayment
from .forms import PurchaseInvoiceForm, PurchaseItemForm, SupplierPaymentForm
from inventory.models import Product, StockMovement


# === تعريف الـ Formset خارج الـ View ===
PurchaseItemFormSet = inlineformset_factory(
    PurchaseInvoice,
    PurchaseItem,
    form=PurchaseItemForm,
    extra=1,
    can_delete=True,
)


class CRUDMixin(LoginRequiredMixin, PermissionRequiredMixin):
    login_url = '/accounts/login/'
    success_message = ''

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        response = super().form_valid(form)
        if self.success_message:
            messages.success(self.request, self.success_message)
        return response


class PurchaseInvoiceListView(CRUDMixin, ListView):
    model = PurchaseInvoice
    template_name = 'purchases/invoice_list.html'
    context_object_name = 'invoices'
    permission_required = 'purchases.view_purchaseinvoice'
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset().select_related('supplier')
        q = self.request.GET.get('q')
        if q:
            qs = qs.filter(invoice_number__icontains=q) | qs.filter(supplier__name__icontains=q)
        return qs.order_by('-date')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        
        for inv in ctx['invoices']:
            paid_total = SupplierPayment.objects.filter(
                invoice=inv
            ).aggregate(total=Sum('amount'))['total'] or 0
            
            inv.paid_amount = paid_total 
            inv.remaining_balance = inv.total_amount - paid_total
            inv.is_fully_paid = inv.remaining_balance <= 0
            
        return ctx


# ✅ تم إصلاح الكلاس بإضافة دالة form_valid بداخله
class PurchaseInvoiceCreateView(CRUDMixin, CreateView):
    model = PurchaseInvoice
    form_class = PurchaseInvoiceForm
    template_name = 'purchases/invoice_form.html'
    success_url = reverse_lazy('purchases:invoice_list')
    permission_required = 'purchases.add_purchaseinvoice'
    success_message = 'تم إضافة فاتورة الشراء بنجاح'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.request.POST:
            ctx['items_formset'] = PurchaseItemFormSet(
                self.request.POST, instance=self.object, prefix='items',
            )
        else:
            ctx['items_formset'] = PurchaseItemFormSet(
                instance=self.object, prefix='items',
            )
        return ctx

    @transaction.atomic
    def form_valid(self, form):
        items_formset = PurchaseItemFormSet(
            self.request.POST, instance=self.object, prefix='items',
        )

        if not items_formset.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        self.object = form.save()

        # ✅ === بداية التعديل: إنشاء دفعة مورد تلقائية ===
        if self.object.paid_amount and self.object.paid_amount > 0:
            SupplierPayment.objects.create(
                supplier=self.object.supplier,
                invoice=self.object,
                amount=self.object.paid_amount,
                date=timezone.now().date(),
                notes="دفعة مقدمة مسجلة تلقائياً مع الفاتورة",
                created_by=self.request.user,
                updated_by=self.request.user,
            )
        # ✅ === نهاية التعديل ===

        items_formset.instance = self.object
        saved_items = items_formset.save(commit=False)

        for item_form in items_formset:
            # تجاهل الصفوف الفاضية أو المعلّمة للحذف
            if not hasattr(item_form, 'cleaned_data') or not item_form.cleaned_data:
                continue
            if item_form.cleaned_data.get('DELETE'):
                continue

            item_instance = item_form.instance
            product = item_form.cleaned_data.get('product')
            new_name = (item_form.cleaned_data.get('new_product_name') or '').strip()

            # === إنشاء منتج جديد لو مفيش منتج مختار واسم المنتج متعبّي ===
            if not product and new_name:
                sku = (item_form.cleaned_data.get('new_product_sku') or '').strip()
                if not sku:
                    sku = f"NEW-{timezone.now().strftime('%Y%m%d%H%M%S%f')}"

                unit = item_form.cleaned_data.get('new_product_unit')
                unit_price = item_form.cleaned_data.get('unit_price') or 0
                conversion = getattr(unit, 'conversion_factor', 1) or 1

                product = Product.objects.create(
                    name=new_name,
                    sku=sku,
                    category=item_form.cleaned_data.get('new_product_category'),
                    base_unit=unit,
                    cost_price=unit_price / conversion,
                    sale_price=(unit_price / conversion) * 1.3,
                    created_by=self.request.user,
                    updated_by=self.request.user,
                )

            # لو لسه مفيش منتج → تجاهل الصف
            if not product:
                continue

            # ربط المنتج بالبند + الفاتورة
            item_instance.product = product
            item_instance.invoice = self.object
            item_instance.save()

            # === إنشاء حركة مخزون ===
            conversion_factor = getattr(item_instance.unit, 'conversion_factor', 1) or 1
            base_qty = item_instance.quantity * conversion_factor

            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.IN,
                product=product,
                quantity=base_qty,
                unit=product.base_unit,
                reference_model='PurchaseInvoice',
                reference_id=self.object.pk,
                created_by=self.object.created_by,
                updated_by=self.object.updated_by,
            )

            # === تحديث تكلفة المنتج ===
            if conversion_factor > 0:
                product.cost_price = item_instance.unit_price / conversion_factor
                product.save(update_fields=['cost_price'])

        # معالجة الحذف
        for obj in items_formset.deleted_objects:
            obj.delete()

        if self.success_message:
            messages.success(self.request, self.success_message)
        return redirect(self.success_url)


class PurchaseInvoiceUpdateView(CRUDMixin, UpdateView):
    model = PurchaseInvoice
    form_class = PurchaseInvoiceForm
    template_name = 'purchases/invoice_form.html'
    success_url = reverse_lazy('purchases:invoice_list')
    permission_required = 'purchases.change_purchaseinvoice'
    success_message = 'تم تعديل الفاتورة بنجاح'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.request.POST:
            ctx['items_formset'] = PurchaseItemFormSet(
                self.request.POST, instance=self.object, prefix='items',
            )
        else:
            ctx['items_formset'] = PurchaseItemFormSet(
                instance=self.object, prefix='items',
            )
        return ctx

    @transaction.atomic
    def form_valid(self, form):
        items_formset = PurchaseItemFormSet(
            self.request.POST, instance=self.object, prefix='items',
        )
        if not items_formset.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        StockMovement.objects.filter(
            reference_model='PurchaseInvoice', reference_id=self.object.pk,
        ).delete()

        form.instance.updated_by = self.request.user
        self.object = form.save()
        items_formset.instance = self.object
        items_formset.save()

        for item in self.object.items.all():
            base_qty = item.quantity * item.unit.conversion_factor
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.IN,
                product=item.product,
                quantity=base_qty,
                unit=item.product.base_unit,
                reference_model='PurchaseInvoice',
                reference_id=self.object.pk,
                created_by=self.object.created_by,
                updated_by=self.object.updated_by,
            )
            if item.unit.conversion_factor > 0:
                item.product.cost_price = item.unit_price / item.unit.conversion_factor
                item.product.save(update_fields=['cost_price'])

        if self.success_message:
            messages.success(self.request, self.success_message)
        return redirect(self.success_url)


class PurchaseInvoiceDeleteView(CRUDMixin, View):
    permission_required = 'purchases.delete_purchaseinvoice'

    @transaction.atomic
    def post(self, request, pk):
        obj = get_object_or_404(PurchaseInvoice, pk=pk)
        StockMovement.objects.filter(
            reference_model='PurchaseInvoice', reference_id=obj.pk,
        ).delete()
        obj.soft_delete(user=request.user)
        messages.success(request, 'تم حذف الفاتورة')
        return redirect('purchases:invoice_list')


# === Supplier Payments ===
class SupplierPaymentListView(CRUDMixin, ListView):
    model = SupplierPayment
    template_name = 'purchases/payment_list.html'
    context_object_name = 'payments'
    permission_required = 'purchases.view_supplierpayment'
    paginate_by = 25

    def get_queryset(self):
        return super().get_queryset().select_related('supplier', 'invoice').order_by('-date')


class SupplierPaymentCreateView(CRUDMixin, CreateView):
    model = SupplierPayment
    form_class = SupplierPaymentForm
    template_name = 'purchases/payment_form.html'
    success_url = reverse_lazy('purchases:payment_list')
    permission_required = 'purchases.add_supplierpayment'
    success_message = 'تم تسجيل الدفعة بنجاح'

    def get_initial(self):
        initial = super().get_initial()
        supplier_id = self.request.GET.get('supplier')
        invoice_id = self.request.GET.get('invoice')

        if supplier_id:
            try: initial['supplier'] = int(supplier_id)
            except: pass
        if invoice_id:
            try: initial['invoice'] = int(invoice_id)
            except: pass
        return initial

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        supplier_id = self.request.GET.get('supplier') or self.request.POST.get('supplier')
        if supplier_id:
            try: ctx['selected_supplier_id'] = int(supplier_id)
            except: pass
        return ctx


class SupplierPaymentDeleteView(CRUDMixin, View):
    permission_required = 'purchases.delete_supplierpayment'

    def post(self, request, pk):
        obj = get_object_or_404(SupplierPayment, pk=pk)
        obj.delete()
        messages.success(request, 'تم حذف الدفعة')
        return redirect('purchases:payment_list')