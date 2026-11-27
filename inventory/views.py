from decimal import Decimal, InvalidOperation

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.urls import reverse_lazy
from django.views.generic import ListView, CreateView, UpdateView, View
from django.contrib import messages
from django.db.models import Sum, Case, When, F, DecimalField

from .models import Category, StockMovement, Unit, Product, Supplier
from .forms import CategoryForm, UnitForm, ProductForm, SupplierForm


class CRUDMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """Mixin موحد لكل عمليات CRUD"""
    login_url = '/accounts/login/'
    success_message = ''

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        response = super().form_valid(form)
        if self.success_message:
            messages.success(self.request, self.success_message)
        return response


# === Categories ===
class CategoryListView(CRUDMixin, ListView):
    model = Category
    template_name = 'inventory/category_list.html'
    context_object_name = 'categories'
    permission_required = 'inventory.view_category'
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get('q')
        if q:
            qs = qs.filter(name__icontains=q)
        return qs


class CategoryCreateView(CRUDMixin, CreateView):
    model = Category
    form_class = CategoryForm
    template_name = 'inventory/category_form.html'
    success_url = reverse_lazy('inventory:category_list')
    permission_required = 'inventory.add_category'
    success_message = 'تم إضافة التصنيف بنجاح'


class CategoryUpdateView(CRUDMixin, UpdateView):
    model = Category
    form_class = CategoryForm
    template_name = 'inventory/category_form.html'
    success_url = reverse_lazy('inventory:category_list')
    permission_required = 'inventory.change_category'
    success_message = 'تم تعديل التصنيف بنجاح'

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        return super().form_valid(form)


class CategoryDeleteView(CRUDMixin, View):
    permission_required = 'inventory.delete_category'

    def post(self, request, pk):
        obj = get_object_or_404(Category, pk=pk)
        obj.soft_delete(user=request.user)
        messages.success(request, 'تم حذف التصنيف')
        return redirect('inventory:category_list')


# === Units ===
class UnitListView(CRUDMixin, ListView):
    model = Unit
    template_name = 'inventory/unit_list.html'
    context_object_name = 'units'
    permission_required = 'inventory.view_unit'
    paginate_by = 25


class UnitCreateView(CRUDMixin, CreateView):
    model = Unit
    form_class = UnitForm
    template_name = 'inventory/unit_form.html'
    success_url = reverse_lazy('inventory:unit_list')
    permission_required = 'inventory.add_unit'
    success_message = 'تم إضافة الوحدة بنجاح'


class UnitUpdateView(CRUDMixin, UpdateView):
    model = Unit
    form_class = UnitForm
    template_name = 'inventory/unit_form.html'
    success_url = reverse_lazy('inventory:unit_list')
    permission_required = 'inventory.change_unit'
    success_message = 'تم تعديل الوحدة بنجاح'


class UnitDeleteView(CRUDMixin, View):
    permission_required = 'inventory.delete_unit'

    def post(self, request, pk):
        obj = get_object_or_404(Unit, pk=pk)
        obj.soft_delete(user=request.user)
        messages.success(request, 'تم حذف الوحدة')
        return redirect('inventory:unit_list')


# === Products ===
class ProductListView(CRUDMixin, ListView):
    model = Product
    template_name = 'inventory/product_list.html'
    context_object_name = 'products'
    permission_required = 'inventory.view_product'
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset().select_related('category', 'base_unit')
        q = self.request.GET.get('q')
        cat = self.request.GET.get('category')
        if q:
            qs = qs.filter(name__icontains=q) | qs.filter(sku__icontains=q)
        if cat:
            qs = qs.filter(category_id=cat)
        return qs


class ProductCreateView(CRUDMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = 'inventory/product_form.html'
    success_url = reverse_lazy('inventory:product_list')
    permission_required = 'inventory.add_product'
    success_message = 'تم إضافة المنتج بنجاح'


class ProductUpdateView(CRUDMixin, UpdateView):
    model = Product
    form_class = ProductForm
    template_name = 'inventory/product_form.html'
    success_url = reverse_lazy('inventory:product_list')
    permission_required = 'inventory.change_product'
    success_message = 'تم تعديل المنتج بنجاح'


class ProductDeleteView(CRUDMixin, View):
    permission_required = 'inventory.delete_product'

    def post(self, request, pk):
        obj = get_object_or_404(Product, pk=pk)
        obj.soft_delete(user=request.user)
        messages.success(request, 'تم حذف المنتج')
        return redirect('inventory:product_list')


# === Suppliers ===
class SupplierListView(CRUDMixin, ListView):
    model = Supplier
    template_name = 'inventory/supplier_list.html'
    context_object_name = 'suppliers'
    permission_required = 'inventory.view_supplier'
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get('q')
        if q:
            qs = qs.filter(name__icontains=q)
        return qs


class SupplierCreateView(CRUDMixin, CreateView):
    model = Supplier
    form_class = SupplierForm
    template_name = 'inventory/supplier_form.html'
    success_url = reverse_lazy('inventory:supplier_list')
    permission_required = 'inventory.add_supplier'
    success_message = 'تم إضافة المورد بنجاح'


class SupplierUpdateView(CRUDMixin, UpdateView):
    model = Supplier
    form_class = SupplierForm
    template_name = 'inventory/supplier_form.html'
    success_url = reverse_lazy('inventory:supplier_list')
    permission_required = 'inventory.change_supplier'
    success_message = 'تم تعديل المورد بنجاح'


class SupplierDeleteView(CRUDMixin, View):
    permission_required = 'inventory.delete_supplier'

    def post(self, request, pk):
        obj = get_object_or_404(Supplier, pk=pk)
        obj.soft_delete(user=request.user)
        messages.success(request, 'تم حذف المورد')
        return redirect('inventory:supplier_list')


# === Inventory Audit ===
class InventoryAuditView(CRUDMixin, ListView):
    model = Product
    template_name = 'inventory/audit_list.html'
    context_object_name = 'products'
    permission_required = 'inventory.view_product'

    def get_queryset(self):
        return super().get_queryset().select_related('category', 'base_unit')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        audit_data = []
        
        for p in context['products']:
            # حساب دقيق يشمل كل أنواع الحركات (IN, OUT, ADJUST)
            stock_in = StockMovement.objects.filter(product=p, movement_type=StockMovement.MovementType.IN).aggregate(total=Sum('quantity'))['total'] or 0
            stock_out = StockMovement.objects.filter(product=p, movement_type=StockMovement.MovementType.OUT).aggregate(total=Sum('quantity'))['total'] or 0
            stock_adj = StockMovement.objects.filter(product=p, movement_type=StockMovement.MovementType.ADJUST).aggregate(total=Sum('quantity'))['total'] or 0
            
            current_stock = (stock_in + stock_adj) - stock_out
            
            audit_data.append({
                'product': p,
                'current_stock': current_stock,
                'is_low': current_stock < p.alert_threshold
            })
            
        context['audit_data'] = audit_data
        return context

    def post(self, request, *args, **kwargs):
        product_id = request.POST.get('product_id')
        try:
            new_qty = Decimal(str(request.POST.get('new_qty')))
        except (ValueError, InvalidOperation):
            messages.error(request, 'الكمية غير صحيحة')
            return redirect('inventory:audit')
        
        if product_id and new_qty >= 0:
            product = get_object_or_404(Product, pk=product_id)
            
            # 1. حذف جميع حركات المخزون القديمة لهذا المنتج لتصفير العداد تماماً
            deleted_count = StockMovement.objects.filter(product=product).delete()[0]
            
            # 2. إنشاء حركة واحدة جديدة (IN) بالكمية الصحيحة
            if new_qty > 0:
                StockMovement.objects.create(
                    product=product,
                    movement_type=StockMovement.MovementType.IN,
                    quantity=new_qty,
                    unit=product.base_unit,
                    notes=f"جرد افتتاحي / تسوية شاملة: تم مسح {deleted_count} حركات سابقة وتسجيل هذا الرصيد",
                    created_by=request.user,
                    updated_by=request.user
                )
            
            messages.success(request, f"تم إعادة ضبط مخزون المنتج: {product.name} إلى {new_qty}")
        
        return redirect('inventory:audit')