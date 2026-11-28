import json
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Case, DecimalField, F, Sum, When
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DetailView, ListView, View

from inventory.models import Category, Product, StockMovement, Unit
from purchases.models import PurchaseInvoice, PurchaseItem, SupplierPayment

from .forms import CustomerForm, SaleInvoiceForm, SaleItemForm, ShiftForm
from .models import Customer, CustomerPayment, FinancialPeriod, SaleInvoice, SaleItem, Shift


# === Mixin ===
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


# === Shifts ===
class ShiftCreateView(CRUDMixin, CreateView):
    model = Shift
    form_class = ShiftForm
    template_name = 'sales/shift_start.html'
    success_url = reverse_lazy('sales:pos')
    permission_required = 'sales.add_shift'
    success_message = 'تم بدء الوردية بنجاح'

    def form_valid(self, form):
        Shift.objects.filter(user=self.request.user, is_active=True).update(is_active=False)
        form.instance.user = self.request.user
        return super().form_valid(form)


class ShiftCloseView(CRUDMixin, View):
    permission_required = 'sales.change_shift'

    @transaction.atomic
    def post(self, request, pk):
        shift = get_object_or_404(Shift, pk=pk, is_active=True)

        try:
            closing_cash = Decimal(str(request.POST.get('closing_cash', 0)))
        except (InvalidOperation, ValueError):
            messages.error(request, 'المبلغ غير صحيح!')
            return redirect('sales:shift_detail', pk=pk)

        # === حساب الرصيد المتوقع نظرياً ===
        invoices = SaleInvoice.objects.filter(shift=shift)

        # المبيعات النقدية فقط هي التي يجب أن تكون في الدرج
        cash_sales = invoices.filter(
            payment_method=SaleInvoice.PaymentMethod.CASH
        ).aggregate(total=Sum('paid_amount'))['total'] or 0

        expected = (shift.opening_cash or 0) + cash_sales

        # حساب العجز أو الزيادة
        variance = closing_cash - expected

        # حفظ البيانات المحاسبية وإغلاق الوردية
        shift.end_time = timezone.now()
        shift.closing_cash = closing_cash
        shift.expected_cash = expected
        shift.variance = variance
        shift.is_active = False
        shift.updated_by = request.user
        shift.save(update_fields=[
            'end_time', 'closing_cash', 'expected_cash',
            'variance', 'is_active', 'updated_by'
        ])

        # رسالة ذكية حسب النتيجة
        msg = 'تم إغلاق الوردية بنجاح. '
        if abs(variance) > 0:
            type_msg = 'عجز ⚠️' if variance < 0 else 'زيادة 💰'
            msg += f'يوجد {type_msg} بمقدار {abs(variance):.2f} ج.م'
        else:
            msg += '✅ الرصيد متطابق تماماً!'

        messages.success(request, msg)
        return redirect('sales:shift_list')


class ShiftListView(CRUDMixin, ListView):
    model = Shift
    template_name = 'sales/shift_list.html'
    context_object_name = 'shifts'
    permission_required = 'sales.view_shift'


class ShiftDetailView(CRUDMixin, DetailView):
    model = Shift
    template_name = 'sales/shift_detail.html'
    context_object_name = 'shift'
    permission_required = 'sales.view_shift'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        shift = self.object
        invoices = SaleInvoice.objects.filter(shift=shift)

        cash_sales = invoices.filter(payment_method=SaleInvoice.PaymentMethod.CASH).aggregate(total=Sum('total_amount'))['total'] or 0
        card_sales = invoices.filter(payment_method=SaleInvoice.PaymentMethod.CARD).aggregate(total=Sum('total_amount'))['total'] or 0
        total_sales_value = invoices.aggregate(total=Sum('total_amount'))['total'] or 0
        
        # ✅ التعديل هنا: استخدام الدالة الذكية من الموديل بدلاً من الحساب اليدوي
        expected_cash = shift.calculate_expected_cash()

        ctx['cash_sales'] = cash_sales
        ctx['card_sales'] = card_sales
        ctx['total_sales_value'] = total_sales_value
        ctx['expected_cash'] = expected_cash # الآن سيظهر 1350 إذا كان هناك سداد ديون
        ctx['invoices_count'] = invoices.count()
        return ctx


# === POS (Point of Sale) ===
# === POS (Point of Sale) ===
class POSView(CRUDMixin, DetailView):
    """الصفحة الرئيسية للكاشير"""
    model = Shift
    template_name = 'sales/pos.html'
    permission_required = 'sales.view_saleinvoice'

    def get_object(self, queryset=None):
        return Shift.objects.filter(user=self.request.user, is_active=True).first()

    @staticmethod
    def _get_descendant_category_ids(root_id):
        """جلب IDs كل التصنيفات الفرعية بشكل متكرر (BFS)"""
        descendants = []
        to_visit = [root_id]
        while to_visit:
            current = to_visit.pop()
            children = list(
                Category.objects.filter(parent_id=current).values_list('pk', flat=True)
            )
            for child_id in children:
                if child_id not in descendants:
                    descendants.append(child_id)
                    to_visit.append(child_id)
        return descendants

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        # --- فلترة التصنيف ---
        selected_cat_id = self.request.GET.get('category')
        selected_cat = None
        products_qs = Product.objects.filter(is_active=True).select_related('base_unit', 'category')

        if selected_cat_id:
            try:
                selected_cat = Category.objects.get(pk=selected_cat_id)
                all_cat_ids = [selected_cat.pk] + self._get_descendant_category_ids(selected_cat.pk)
                products_qs = products_qs.filter(category_id__in=all_cat_ids)
            except (Category.DoesNotExist, ValueError):
                selected_cat_id = None
                selected_cat = None

        # --- تحضير بيانات المنتجات للواجهة ---
        products_data = []
        sub_units = list(
            Unit.objects
            .filter(conversion_factor__gt=1, is_active=True)
            .values('id', 'name', 'symbol', 'conversion_factor')
        )

        for p in products_qs.select_related('base_unit'):
            base_price = float(p.sale_price)

            units_options = [
                {
                    'symbol': p.base_unit.symbol,
                    'price': base_price,
                    'qty': 1,
                }
            ]
            for u in sub_units:
                factor = float(u['conversion_factor'])
                units_options.append({
                    'symbol': u['symbol'],
                    'price': round(base_price * factor, 2),
                    'qty': factor,
                })

            products_data.append({
                'id': p.id,
                'name': p.name,
                'sku': p.sku,
                'units': units_options,
                'display_image': p.get_display_image,
                # ✅ إضافة بيانات المخزون للتنبيهات
                'current_stock': float(p.current_stock),
                'alert_threshold': p.alert_threshold,
            })

        ctx['products'] = products_data
        ctx['customers'] = Customer.objects.filter(is_active=True).values(
            'id', 'name', 'current_balance'
        )

        # --- قائمة التصنيفات للفلترة (الرئيسية فقط) ---
        ctx['categories'] = Category.objects.filter(level=0, is_active=True).order_by('name')
        ctx['selected_category_id'] = int(selected_cat_id) if selected_cat_id else None
        ctx['selected_category'] = selected_cat

        # --- فواتير الوردية الحالية ---
        if self.object:
            ctx['recent_invoices'] = (
                SaleInvoice.objects
                .filter(shift=self.object)
                .order_by('-created_at')[:5]
            )
            # ✅ فواتير الوردية كاملة للمراجعة داخل المودال
            ctx['shift_invoices'] = (
                SaleInvoice.objects
                .filter(shift=self.object)
                .select_related('customer')
                .order_by('-created_at')[:50]
            )
        else:
            ctx['recent_invoices'] = SaleInvoice.objects.none()
            ctx['shift_invoices'] = SaleInvoice.objects.none()

        return ctx


# في sales/views.py
class BuyersLogView(CRUDMixin, ListView):
    template_name = 'sales/buyers_log.html'
    context_object_name = 'invoices'
    permission_required = 'sales.view_saleinvoice'
    paginate_by = 30

    def get_queryset(self):
        qs = SaleInvoice.objects.select_related('customer', 'shift').order_by('-created_at')
        search = self.request.GET.get('q')
        if search:
            # البحث في الأسماء اليدوية OR أسماء العملاء المسجلين OR رقم الفاتورة
            qs = qs.filter(
                models.Q(buyer_name__icontains=search) | 
                models.Q(customer__name__icontains=search) |
                models.Q(invoice_number__icontains=search)
            )
        return qs
# === Sale Creation (POS) ===
# === Sale Creation (POS) ===
class SaleCreateView(CRUDMixin, View):
    """معالجة عملية البيع عبر POST فقط"""
    permission_required = 'sales.add_saleinvoice'

    @staticmethod
    def _parse_items(request):
        """قراءة السلة والتحقق منها بالأسماء الجديدة"""
        items_json = request.POST.get('items_json')
        if not items_json:
            raise ValidationError('السلة فارغة!')
        try:
            items_data = json.loads(items_json)
        except (ValueError, TypeError):
            raise ValidationError('خطأ في تنسيق البيانات')

        validated_items = []
        for item in items_data:
            if 'id' not in item or 'price' not in item or 'qty' not in item:
                raise ValidationError(f"بيانات صنف غير مكتملة: {item}")

            validated_items.append({
                'id': item['id'],
                'price': Decimal(str(item['price'])),
                'base_qty': Decimal(str(item.get('baseQty', 1))),
                'qty': int(item['qty'])
            })

        if not validated_items:
            raise ValidationError('السلة فارغة!')
        return validated_items

    @staticmethod
    def _generate_invoice_number():
        today_prefix = timezone.now().strftime('%Y%m%d')
        last_inv = (
            SaleInvoice.objects
            .filter(invoice_number__startswith=f"{today_prefix}-")
            .order_by('-invoice_number')
            .first()
        )
        next_num = 1
        if last_inv:
            try:
                next_num = int(last_inv.invoice_number.split('-')[-1]) + 1
            except (ValueError, IndexError):
                pass
        return f"{today_prefix}-{next_num:04d}"

    @staticmethod
    def _get_stock(product):
        stock = StockMovement.objects.filter(product=product).aggregate(
            total_in=Sum(Case(When(movement_type=StockMovement.MovementType.IN, then=F('quantity')), default=0, output_field=DecimalField())),
            total_out=Sum(Case(When(movement_type=StockMovement.MovementType.OUT, then=F('quantity')), default=0, output_field=DecimalField())),
        )
        return (stock['total_in'] or 0) - (stock['total_out'] or 0)

    def post(self, request, *args, **kwargs):
        try:
            items_data = self._parse_items(request)
        except ValidationError as e:
            messages.error(request, e.message)
            return redirect('sales:pos')

        shift = Shift.objects.filter(user=request.user, is_active=True).first()
        if not shift:
            messages.error(request, 'يجب بدء وردية أولاً!')
            return redirect('sales:shift_start')

        payment_method = request.POST.get('payment_method', SaleInvoice.PaymentMethod.CASH)
        if payment_method not in SaleInvoice.PaymentMethod.values:
            messages.error(request, 'طريقة دفع غير صحيحة!')
            return redirect('sales:pos')

        customer = None
        customer_id = request.POST.get('customer_id')
        if customer_id:
            try:
                customer = Customer.objects.select_for_update().get(pk=customer_id)
            except Customer.DoesNotExist:
                messages.error(request, 'العميل غير موجود!')
                return redirect('sales:pos')

        if payment_method == SaleInvoice.PaymentMethod.CREDIT and not customer:
            messages.error(request, 'البيع الآجل يتطلب اختيار عميل!')
            return redirect('sales:pos')

        # ✅ التقاط اسم المشتري اليدوي (للبيع النقدي فقط)
        buyer_name = ''
        if payment_method != SaleInvoice.PaymentMethod.CREDIT and not customer:
            buyer_name = request.POST.get('buyer_name', '').strip()[:200]

        try:
            with transaction.atomic():
                invoice = None
                invoice_number = None
                for attempt in range(5):
                    try:
                        invoice_number = self._generate_invoice_number()
                        invoice = SaleInvoice.objects.create(
                            shift=shift,
                            customer=customer,
                            invoice_number=invoice_number,
                            created_by=request.user,
                            updated_by=request.user,
                            payment_method=payment_method,
                            buyer_name=buyer_name,  # ✅ الحقل الجديد
                        )
                        break
                    except IntegrityError:
                        if attempt == 4:
                            raise ValidationError('تعذر توليد رقم فاتورة فريد.')
                        time.sleep(0.05)

                total = Decimal('0')
                for item_data in items_data:
                    try:
                        product = Product.objects.select_for_update().get(pk=item_data['id'])
                    except Product.DoesNotExist:
                        raise ValidationError(f"المنتج برقم {item_data['id']} غير موجود")

                    # حساب الكمية الإجمالية بالوحدة الأساسية (مثلاً: 2 كرتونة × 4 = 8 لتر)
                    total_base_qty = item_data['base_qty'] * item_data['qty']

                    if total_base_qty <= 0:
                        raise ValidationError(f"الكمية غير صحيحة للمنتج: {product.name}")

                    current_stock = self._get_stock(product)
                    if current_stock < total_base_qty:
                        raise ValidationError(
                            f"المخزون غير كافٍ للمنتج: {product.name} "
                            f"(المتاح: {current_stock}, المطلوب: {total_base_qty})"
                        )

                    sale_item = SaleItem.objects.create(
                        invoice=invoice,
                        product=product,
                        quantity=total_base_qty,      # تخزين الكمية محولة للوحدة الأساسية
                        unit_price=item_data['price'], # استخدام السعر المرسل من الواجهة
                        cost_price=product.cost_price or 0,
                    )
                    total += sale_item.line_total

                if payment_method == SaleInvoice.PaymentMethod.CREDIT:
                    paid_amount = Decimal('0')
                else:
                    try:
                        paid_amount = Decimal(str(request.POST.get('paid_amount', total)))
                    except (InvalidOperation, TypeError):
                        paid_amount = total

                invoice.total_amount = total
                invoice.paid_amount = paid_amount
                invoice.save(update_fields=['total_amount', 'paid_amount'])

                remaining = total - paid_amount
                if remaining > 0:
                    if not customer:
                        raise ValidationError('يوجد مبلغ متبقٍّ — يجب اختيار عميل!')
                    customer.current_balance += remaining
                    customer.save(update_fields=['current_balance'])

            messages.success(request, f'تم بيع فاتورة رقم #{invoice_number} بنجاح')

        except ValidationError as e:
            messages.error(request, e.message)
        except Exception as e:
            messages.error(request, f'خطأ غير متوقع: {e}')

        return redirect('sales:pos')


# === Reports & Customers Views ===
class ReportsView(CRUDMixin, View):
    permission_required = 'sales.view_saleinvoice'

    def get(self, request, *args, **kwargs):
        try:
            days_back = int(request.GET.get('days', 7))
        except:
            days_back = 7
        if days_back <= 0:
            days_back = 7

        start_date = date.today() - timedelta(days=days_back)
        invoices = SaleInvoice.objects.filter(
            created_at__date__gte=start_date, is_active=True
        ).select_related('shift')

        total_sales = invoices.aggregate(total=Sum('total_amount'))['total'] or 0
        total_cost = SaleItem.objects.filter(invoice__in=invoices).aggregate(
            cost=Sum(F('quantity') * F('cost_price'))
        )['cost'] or 0
        net_profit = total_sales - total_cost

        daily_stats = []
        for i in range(days_back):
            d = date.today() - timedelta(days=i)
            day_sales = invoices.filter(created_at__date=d).aggregate(
                total=Sum('total_amount')
            )['total'] or 0
            daily_stats.append({'date': d, 'sales': day_sales})

        context = {
            'total_sales': total_sales,
            'net_profit': net_profit,
            'daily_stats': daily_stats,
            'invoices': invoices.order_by('-created_at')[:10],
            'days_back': days_back,
        }
        return render(request, 'sales/reports.html', context)


class FinancialReportsView(CRUDMixin, ListView):
    """صفحة التقارير المالية الشاملة للورديات المغلقة"""
    model = Shift
    template_name = 'sales/financial_reports.html'
    context_object_name = 'shifts'
    permission_required = 'sales.view_shift'
    paginate_by = 20

    def get_queryset(self):
        # عرض الورديات المغلقة فقط مرتبة من الأحدث للأقدم
        return (
            Shift.objects
            .filter(is_active=False, end_time__isnull=False)
            .select_related('user')
            .order_by('-end_time')
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        # الإحصائيات تُحسب على كل الورديات المغلقة (وليس الصفحة الحالية فقط)
        stats = self.get_queryset().aggregate(
            total_opening=Sum('opening_cash'),
            total_expected=Sum('expected_cash'),
            total_closing=Sum('closing_cash'),
            total_variance=Sum('variance'),
        )

        ctx['stats'] = {
            'total_opening': stats['total_opening'] or 0,
            'total_expected': stats['total_expected'] or 0,
            'total_closing': stats['total_closing'] or 0,
            'total_variance': stats['total_variance'] or 0,
        }

        return ctx


class CustomerListView(CRUDMixin, ListView):
    model = Customer
    template_name = 'sales/customer_list.html'
    context_object_name = 'customers'
    permission_required = 'sales.view_customer'


class CustomerCreateView(CRUDMixin, CreateView):
    model = Customer
    form_class = CustomerForm
    template_name = 'inventory/generic_form.html'
    success_url = reverse_lazy('sales:pos')
    permission_required = 'sales.add_customer'
    success_message = 'تم إضافة العميل بنجاح'


class CustomerDebtsView(CRUDMixin, ListView):
    model = Customer
    template_name = 'sales/customer_debts.html'
    context_object_name = 'customers'
    permission_required = 'sales.view_customer'

    def get_queryset(self):
        return Customer.objects.filter(current_balance__gt=0).order_by('-current_balance')


class CustomerPaymentView(CRUDMixin, View):
    permission_required = 'sales.change_customer'

    @transaction.atomic
    def post(self, request, pk):
        customer = get_object_or_404(Customer, pk=pk)
        try:
            amount = Decimal(str(request.POST.get('amount', 0)))
        except:
            messages.error(request, 'المبلغ غير صحيح')
            return redirect('sales:customer_debts')

        if amount > 0 and amount <= customer.current_balance:
            # ✅ جلب الوردية النشطة للكاشير الحالي
            current_shift = Shift.objects.filter(user=request.user, is_active=True).first()
            
            customer.current_balance -= amount
            customer.save(update_fields=['current_balance'])
            
            CustomerPayment.objects.create(
                customer=customer, 
                amount=amount,
                shift=current_shift, # ✅ حفظ الوردية مع الدفعة
                created_by=request.user, 
                notes="سداد دين"
            )
            messages.success(request, f'تم سداد مبلغ {amount} ج.م')
        else:
            messages.error(request, 'المبلغ غير صحيح')

        return redirect('sales:customer_debts')


class CustomerQuickAddView(CRUDMixin, View):
    permission_required = 'sales.add_customer'

    def post(self, request):
        name = request.POST.get('name')
        phone = request.POST.get('phone', '')
        if name:
            customer = Customer.objects.create(
                name=name, phone=phone,
                created_by=request.user, updated_by=request.user
            )
            return JsonResponse({
                'success': True,
                'id': customer.pk,
                'name': customer.name,
                'balance': str(customer.current_balance),
            })
        return JsonResponse({'success': False})

class ComprehensiveReportsView(CRUDMixin, View):
    """لوحة تحكم شاملة تجمع كل مؤشرات الأداء"""

    permission_required = 'sales.view_saleinvoice'

    def get(self, request, *args, **kwargs):
        # === 1. تحديد الفترة المالية الحالية ===
        period_id = request.GET.get('period')
        show_all = request.GET.get('show_all') == '1'
        current_period = None

        if show_all:
            current_period = None
        elif period_id:
            current_period = get_object_or_404(FinancialPeriod, pk=period_id)
        else:
            current_period = FinancialPeriod.objects.filter(is_active=True).first()

        # === 2. الفلاتر الديناميكية ===
        date_from = request.GET.get('date_from')
        date_to = request.GET.get('date_to')
        shift_id = request.GET.get('shift')
        category_id = request.GET.get('category')

        is_default_period = False

        if show_all:
            date_from = None
            date_to = None
        elif not date_from and not date_to:
            if current_period:
                date_from = current_period.start_date.strftime('%Y-%m-%d')
                date_to = (
                    current_period.end_date.strftime('%Y-%m-%d')
                    if current_period.end_date
                    else date.today().strftime('%Y-%m-%d')
                )
            else:
                today = date.today()
                start_of_week = today - timedelta(days=today.weekday())
                date_from = start_of_week.strftime('%Y-%m-%d')
                date_to = today.strftime('%Y-%m-%d')

            is_default_period = True

        # === 3. بناء QuerySet الفواتير ===
        invoices_qs = (
            SaleInvoice.objects
            .filter(is_active=True)
            .select_related('shift', 'customer')
        )

        if date_from and date_to:
            invoices_qs = invoices_qs.filter(
                created_at__date__range=[date_from, date_to]
            )
        elif date_from:
            invoices_qs = invoices_qs.filter(created_at__date__gte=date_from)
        elif date_to:
            invoices_qs = invoices_qs.filter(created_at__date__lte=date_to)

        if shift_id:
            invoices_qs = invoices_qs.filter(shift_id=shift_id)

        # === 4. إحصائيات المبيعات ===
        sales_stats = invoices_qs.aggregate(
            total_sales=Sum('total_amount'),
            cash_sales=Sum(Case(
                When(payment_method='CASH', then=F('total_amount')),
                default=0,
                output_field=DecimalField(),
            )),
            credit_sales=Sum(Case(
                When(payment_method='CREDIT', then=F('total_amount')),
                default=0,
                output_field=DecimalField(),
            )),
            card_sales=Sum(Case(
                When(payment_method='CARD', then=F('total_amount')),
                default=0,
                output_field=DecimalField(),
            )),
        )

        # حساب التكلفة والربح
        items_qs = SaleItem.objects.filter(invoice__in=invoices_qs)
        cost_stats = items_qs.aggregate(
            total_cost=Sum(F('quantity') * F('cost_price'))
        )

        total_sales = sales_stats['total_sales'] or 0
        total_cost = cost_stats['total_cost'] or 0
        net_profit = total_sales - total_cost

        # === 5. إحصائيات المخزون والمشتريات ===
        inventory_value = Product.objects.filter(is_active=True).aggregate(
            value=Sum(F('cost_price') * F('alert_threshold')) # حساب تقريبي سريع
        )['value'] or 0

        supplier_debts_items = PurchaseItem.objects.filter(
            invoice__is_active=True
        ).aggregate(
            total_debt=Sum(F('quantity') * F('unit_price'))
        )['total_debt'] or 0

        paid_to_suppliers = SupplierPayment.objects.aggregate(
            total_paid=Sum('amount')
        )['total_paid'] or 0

        remaining_supplier_debt = max(0, supplier_debts_items - paid_to_suppliers)

        # === 6. إحصائيات الورديات ===
        shifts_qs = Shift.objects.filter(is_active=False)

        if date_from and date_to:
            shifts_qs = shifts_qs.filter(
                end_time__date__range=[date_from, date_to]
            )

        variance_stats = shifts_qs.aggregate(
            total_variance=Sum('variance'),
            total_expected=Sum('expected_cash'),
        )

        # === 7. الأصناف الأكثر مبيعاً ===
        top_products = items_qs.values('product__name').annotate(
            qty_sold=Sum('quantity'),
            revenue=Sum(F('quantity') * F('unit_price')),
        ).order_by('-revenue')[:10]

        # === 8. تفاصيل التكلفة العالية ===
        top_costly_items = items_qs.select_related('product').annotate(
            total_line_cost=F('quantity') * F('cost_price'),
            total_line_revenue=F('quantity') * F('unit_price'),
        ).order_by('-total_line_cost')[:10]

        # === 9. ديون الموردين ===
        top_suppliers_debt = (
            PurchaseItem.objects
            .filter(invoice__is_active=True)
            .values('invoice__supplier_id', 'invoice__supplier__name')
            .annotate(total_invoice=Sum(F('quantity') * F('unit_price')))
            .order_by('-total_invoice')[:5]
        )

        supplier_ids = [s['invoice__supplier_id'] for s in top_suppliers_debt]
        payments_map = dict(
            SupplierPayment.objects
            .filter(supplier_id__in=supplier_ids)
            .values('supplier_id')
            .annotate(total=Sum('amount'))
            .values_list('supplier_id', 'total')
        )

        suppliers_details = []
        for sup in top_suppliers_debt:
            paid = payments_map.get(sup['invoice__supplier_id'], Decimal('0'))
            remaining = max(
                Decimal('0'),
                (sup['total_invoice'] or Decimal('0')) - paid,
            )
            if remaining > 0:
                suppliers_details.append({
                    'name': sup['invoice__supplier__name'],
                    'total': sup['total_invoice'],
                    'paid': paid,
                    'remaining': remaining,
                })

        # === 10. الورديات المغلقة حديثاً ===
        recent_shifts = (
            Shift.objects
            .filter(is_active=False)
            .select_related('user')
            .order_by('-end_time')[:5]
        )

        # === 11. حركة الخزنة (المدفوع نقداً + سداد العملاء) ===
        # ✅ نحسبهم بره بلوك current_period عشان يشتغلوا في كل الحالات
        cash_paid_total = invoices_qs.filter(
            payment_method='CASH'
        ).aggregate(total=Sum('paid_amount'))['total'] or Decimal('0')

        customer_payments_total = CustomerPayment.objects.filter(
            date__range=[date_from, date_to],
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

        # === 12. رصيد الخزنة الحالي ===
        active_shift = Shift.objects.filter(
            user=request.user, is_active=True
        ).first()

        last_closed_shift = Shift.objects.filter(
            is_active=False
        ).order_by('-end_time').first()

        if current_period:
            # ✅ invoices_qs مفلتر بالفعل بـ is_active=True من فوق
            current_safe_balance = (
                (current_period.opening_safe_balance or Decimal('0'))
                + cash_paid_total
                + customer_payments_total
            )
        else:
            current_safe_balance = Decimal('0')
            if active_shift:
                # ✅ فلتر is_active=True عشان لو مسحت فاتورة من الوردية النشطة تنقص فوراً
                current_cash_sales = SaleInvoice.objects.filter(
                    shift=active_shift,
                    payment_method='CASH',
                    is_active=True,
                ).aggregate(total=Sum('paid_amount'))['total'] or 0

                current_safe_balance = (
                    (active_shift.opening_cash or 0) + current_cash_sales
                )
            elif last_closed_shift:
                current_safe_balance = last_closed_shift.closing_cash or 0

        # === 13. إضافة cash_paid جوه sales_stats للقالب ===
        sales_stats['cash_paid'] = cash_paid_total

        # === 14. السياق ===
        context = {
            'current_period': current_period,
            'all_periods': FinancialPeriod.objects.all().order_by('-start_date'),
            'show_all': show_all,
            'sales_stats': sales_stats,
            'net_profit': net_profit,
            'total_cost': total_cost,
            'inventory_value': inventory_value,
            'remaining_supplier_debt': remaining_supplier_debt,
            'variance_stats': variance_stats,
            'top_products': list(top_products),
            'top_costly_items': list(top_costly_items.values(
                'product__name', 'quantity', 'unit_price', 'cost_price',
                'total_line_cost', 'total_line_revenue',
            )),
            'suppliers_details': suppliers_details,
            'recent_shifts': recent_shifts,
            'filters': {
                'date_from': date_from,
                'date_to': date_to,
                'shift': shift_id,
                'is_default_period': is_default_period,
                'period': current_period.pk if current_period else None,
                'show_all': show_all,
            },
            'shifts': Shift.objects.filter(is_active=False).order_by('-end_time')[:5],
            'current_safe_balance': current_safe_balance,
            'active_shift': active_shift,
            'last_closed_shift': last_closed_shift,
            # ✅ المتغيرات الجديدة للقالب
            'cash_paid_total': cash_paid_total,
            'customer_payments_total': customer_payments_total,
        }
        return render(request, 'sales/comprehensive_reports.html', context)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        today = date.today()

        # === بدء فترة جديدة (استمرارية محاسبية — ترحيل الرصيد) ===
        if action == 'start_new_period':
            # 1. إغلاق الفترة النشطة الحالية
            FinancialPeriod.objects.filter(is_active=True).update(
                is_active=False,
                end_date=today,
                updated_by=request.user,
            )

            # 2. حساب رصيد الإغلاق من آخر وردية مغلقة
            last_shift = (
                Shift.objects
                .filter(is_active=False, end_time__isnull=False)
                .order_by('-end_time')
                .first()
            )
            closing_balance = (
                last_shift.closing_cash
                if last_shift and last_shift.closing_cash
                else Decimal('0')
            )

            # 3. إنشاء الفترة الجديدة مع ترحيل الرصيد
            new_period = FinancialPeriod.objects.create(
                name=f"فترة {today.strftime('%Y-%m-%d')}",
                start_date=today,
                opening_safe_balance=closing_balance,
                is_active=True,
                created_by=request.user,
                updated_by=request.user,
            )

            messages.success(
                request,
                f'تم بدء فترة مالية جديدة: «{new_period.name}» '
                f'برصيد افتتاحي {closing_balance} ج.م (ترحيل الرصيد).'
            )
            return redirect('sales:comprehensive_reports')

        # === تصفير الخزنة أسبوعيًا (بداية نظيفة — رصيد 0) ===
        if action == 'reset_safe':
            # 1. إغلاق الفترة النشطة الحالية
            old_period = FinancialPeriod.objects.filter(is_active=True).first()

            snapshot_balance = Decimal('0')
            if old_period:
                snapshot_balance = old_period.opening_safe_balance or Decimal('0')
                old_period.is_active = False
                old_period.end_date = today
                old_period.updated_by = request.user
                old_period.save(update_fields=[
                    'is_active', 'end_date', 'updated_by',
                ])

            # 2. تصفير رصيد الافتتاح لأي وردية نشطة
            active_shift = Shift.objects.filter(
                user=request.user, is_active=True
            ).first()
            if active_shift:
                active_shift.opening_cash = Decimal('0')
                active_shift.save(update_fields=['opening_cash'])

            # 3. إنشاء فترة جديدة برصيد افتتاحي = 0
            new_period = FinancialPeriod.objects.create(
                name=f"فترة مصفّرة {today.strftime('%Y-%m-%d')}",
                start_date=today,
                opening_safe_balance=Decimal('0'),  # ✅ تصفير كامل
                is_active=True,
                created_by=request.user,
                updated_by=request.user,
            )

            messages.success(
                request,
                f'تم تصفير الخزنة وبدء فترة جديدة: «{new_period.name}» '
                f'برصيد افتتاحي 0 ج.م. '
                f'(الرصيد السابق: {snapshot_balance} ج.م — مؤرشف في الفترة السابقة).'
            )
            return redirect('sales:comprehensive_reports')

        return redirect('sales:comprehensive_reports')
    
# أضف هذا الكلاس في sales/views.py

class SaleInvoiceDeleteView(CRUDMixin, View):
    permission_required = 'sales.delete_saleinvoice'

    @transaction.atomic
    def post(self, request, pk):
        invoice = get_object_or_404(SaleInvoice, pk=pk, is_active=True)
        
        # 1. إرجاع المخزون (Reverse Stock Movement)
        for item in invoice.items.all():
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.IN, # حركة وارد لإرجاع البضاعة للمخزن
                product=item.product,
                quantity=item.quantity,
                unit=item.product.base_unit,
                reference_model='SaleInvoiceDelete',
                reference_id=invoice.pk,
                notes=f"إرجاع مخزون بسبب حذف فاتورة #{invoice.invoice_number}",
                created_by=request.user,
                updated_by=request.user,
            )

        # 2. إرجاع رصيد العميل لو كانت الفاتورة آجل (Reverse Customer Balance)
        if invoice.payment_method == SaleInvoice.PaymentMethod.CREDIT and invoice.customer:
            invoice.customer.current_balance -= invoice.remaining_amount
            invoice.customer.save(update_fields=['current_balance'])

        # 3. الحذف الناعم للفاتورة (Soft Delete)
        invoice.soft_delete(user=request.user)
        
        messages.success(request, f'تم حذف الفاتورة #{invoice.invoice_number} بنجاح وإرجاع المخزون والأرصدة.')
        
        # العودة لنفس الصفحة اللي المستخدم كان فيها
        return redirect(request.META.get('HTTP_REFERER', 'sales:pos'))