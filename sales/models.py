from decimal import Decimal

from django.db import models, transaction
from django.conf import settings
from django.db.models.aggregates import Sum

from inventory.models import AuditModel, SoftDeleteModel, Product, Unit, StockMovement


# === Customers ===
class Customer(AuditModel, SoftDeleteModel):
    """عميل — لحساب المبيعات الآجلة والديون"""
    name = models.CharField(max_length=200, verbose_name='اسم العميل')
    phone = models.CharField(max_length=20, blank=True, verbose_name='رقم الهاتف')
    address = models.TextField(blank=True, verbose_name='العنوان')
    current_balance = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name='الرصيد الحالي (عليه)'
    )

    class Meta:
        verbose_name = 'عميل'
        verbose_name_plural = 'العملاء'
        ordering = ['name']

    def __str__(self):
        return self.name


# === Shifts ===
class Shift(AuditModel):
    """الوردية: لتحديد فترة عمل الكاشير وحساب العهدة"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='shifts', verbose_name='الكاشير'
    )
    start_time = models.DateTimeField(auto_now_add=True, verbose_name='وقت البدء')
    end_time = models.DateTimeField(null=True, blank=True, verbose_name='وقت الانتهاء')

    # === إدارة النقدية ===
    opening_cash = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name='رصيد الافتتاحي'
    )
    closing_cash = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='رصيد الختامي الفعلي'
    )
    expected_cash = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name='الرصيد المتوقع نظرياً'
    )
    variance = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name='العجز / الزيادة'
    )

    is_active = models.BooleanField(default=True, verbose_name='نشطة')

    class Meta:
        verbose_name = 'وردية'
        verbose_name_plural = 'الورديات'
        ordering = ['-start_time']

    def __str__(self):
        return f"وردية {self.user} - {self.start_time.strftime('%Y-%m-%d %H:%M')}"

    # === خصائص مساعدة ===
    @property
    
    def cash_sales(self):
        """إجمالي المبيعات النقدية المدفوعة فعلياً خلال الوردية"""
        return (
            self.invoices
            .filter(payment_method=SaleInvoice.PaymentMethod.CASH, is_active=True)
            .aggregate(total=models.Sum('paid_amount'))['total']
            or Decimal('0')
        )

    @property
    def card_sales(self):
        """إجمالي المبيعات بالبطاقة خلال الوردية"""
        return (
            self.invoices
            .filter(payment_method=SaleInvoice.PaymentMethod.CARD)
            .aggregate(total=models.Sum('total_amount'))['total']
            or Decimal('0')
        )

    @property
    def total_sales(self):
        """إجمالي كل المبيعات (نقدي + بطاقة + آجل)"""
        return (
            self.invoices
            .aggregate(total=models.Sum('total_amount'))['total']
            or Decimal('0')
        )

    def calculate_expected_cash(self):
        """حساب الرصيد النقدي المتوقع = افتتاحي + مبيعات نقدية + سداد ديون عملاء"""
        base_cash = (self.opening_cash or Decimal('0')) + self.cash_sales
        
        # ✅ إضافة إجمالي دفعات العملاء المرتبطة بهذه الوردية
        customer_payments_total = self.customer_payments.aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0')
        
        return base_cash + customer_payments_total

    def close(self, closing_cash, user=None):
        """
        إغلاق الوردية:
        1. حساب المتوقع نظرياً
        2. مقارنته بالفعلي
        3. حساب الفرق (عجز/زيادة)
        """
        from django.utils import timezone

        closing_cash = Decimal(str(closing_cash))
        expected = self.calculate_expected_cash()

        self.end_time = timezone.now()
        self.closing_cash = closing_cash
        self.expected_cash = expected
        self.variance = closing_cash - expected  # موجب = زيادة, سالب = عجز
        self.is_active = False
        if user:
            self.updated_by = user

        self.save(update_fields=[
            'end_time', 'closing_cash', 'expected_cash',
            'variance', 'is_active', 'updated_by',
        ])
        return self


# === Sale Invoices ===
class SaleInvoice(AuditModel, SoftDeleteModel):
    """فاتورة بيع (أمر بيع)"""
    class PaymentMethod(models.TextChoices):
        CASH = 'CASH', 'نقدي'
        CARD = 'CARD', 'بطاقة'
        CREDIT = 'CREDIT', 'آجل (دين)'

    invoice_number = models.CharField(max_length=50, unique=True, verbose_name='رقم الفاتورة')
    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT,
        related_name='invoices', verbose_name='الوردية'
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='invoices', verbose_name='العميل'
    )
    payment_method = models.CharField(
        max_length=6, choices=PaymentMethod.choices,
        default=PaymentMethod.CASH, verbose_name='طريقة الدفع'
    )
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='الإجمالي')
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='المبلغ المدفوع')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')

    # ✅ اسم المشتري اليدوي (للبيع النقدي دون تسجيل عميل)
    buyer_name = models.CharField(
        max_length=200, blank=True,
        verbose_name='اسم المشتري (يدوي)',
        help_text='يُستخدم للبيع النقدي دون تسجيل عميل — للتوثيق فقط'
    )

    class Meta:
        verbose_name = 'فاتورة بيع'
        verbose_name_plural = 'فواتير البيع'
        ordering = ['-created_at']

    def __str__(self):
        return f"#{self.invoice_number}"

    @property
    def remaining_amount(self):
        """المبلغ المتبقي على العميل لهذه الفاتورة."""
        return (self.total_amount or 0) - (self.paid_amount or 0)

    @property
    def customer_display(self):
        """اسم العميل للعرض: العميل المسجل أولاً، ثم الاسم اليدوي، ثم 'عميل نقدي'"""
        if self.customer_id:
            return self.customer.name
        if self.buyer_name:
            return self.buyer_name
        return 'عميل نقدي (عام)'


# === Sale Items ===
class SaleItem(models.Model):
    """صنف داخل فاتورة البيع"""
    invoice = models.ForeignKey(
        SaleInvoice, on_delete=models.CASCADE,
        related_name='items', verbose_name='الفاتورة'
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        related_name='sale_items', verbose_name='المنتج'
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=4, verbose_name='الكمية')
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='سعر الوحدة وقت البيع')

    # نحتفظ بسعر التكلفة وقت البيع لحساب الربح بدقة لاحقاً
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='سعر التكلفة')

    class Meta:
        verbose_name = 'صنف مبيعات'
        verbose_name_plural = 'أصناف المبيعات'

    @property
    def line_total(self):
        return self.quantity * self.unit_price

    def save(self, *args, **kwargs):
        # حفظ سعر التكلفة تلقائياً من المنتج إذا لم يُحدد
        if not self.cost_price and self.product_id:
            # يمكنك هنا وضع منطق متوسط التكلفة، حالياً نأخذ سعر البيع كقيمة افتراضية للتبسيط
            # أو نضيف حقل cost في نموذج Product
            self.cost_price = self.unit_price
        super().save(*args, **kwargs)

        # إنشاء حركة مخزون OUT عند حفظ الصنف
        if self.pk:  # تأكد أنه تم الحفظ
            self._create_stock_movement()

    def _create_stock_movement(self):
        StockMovement.objects.create(
            movement_type=StockMovement.MovementType.OUT,
            product=self.product,
            quantity=self.quantity,
            unit=self.product.base_unit,  # نفترض البيع بالوحدة الأساسية حالياً
            reference_model='SaleInvoice',
            reference_id=self.invoice.pk,
            created_by=self.invoice.created_by,
            updated_by=self.invoice.updated_by,
        )


class CustomerPayment(AuditModel):
    """سجل لدفعات العملاء (سداد الديون)"""
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT,
        related_name='payments', verbose_name='العميل'
    )
    # ✅ ربط الدفعة بالوردية النشطة وقت السداد
    shift = models.ForeignKey(
        'Shift', on_delete=models.SET_NULL, 
        null=True, blank=True, 
        related_name='customer_payments', 
        verbose_name='الوردية'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='المبلغ')
    date = models.DateField(auto_now_add=True, verbose_name='تاريخ السداد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')

    class Meta:
        verbose_name = 'دفعة عميل'
        verbose_name_plural = 'دفعات العملاء'
        ordering = ['-date']

    def __str__(self):
        return f"{self.customer.name} - {self.amount}"
    
    
# === Financial Periods ===
class FinancialPeriod(AuditModel):
    """تحديد الفترات المالية (أسبوعية/شهرية) لعزل البيانات في التقارير"""
    name = models.CharField(
        max_length=100,
        verbose_name='اسم الفترة',
    )
    start_date = models.DateField(
        verbose_name='تاريخ البدء',
    )
    end_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ الانتهاء',
    )
    opening_safe_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        verbose_name='رصيد الخزنة الافتتاحي للفترة',
    )
    is_active = models.BooleanField(
        default=False,
        verbose_name='نشطة حالياً',
    )

    class Meta:
        verbose_name = 'فترة مالية'
        verbose_name_plural = 'الفترات المالية'
        ordering = ['-start_date']

    def __str__(self):
        return self.name