from django.db import models
from django.conf import settings
from django.db.models.fields import TextField

from inventory.models import (
    AuditModel,
    SoftDeleteModel,
    Product,
    Unit,
    Supplier,
    StockMovement,
)


class PurchaseInvoice(AuditModel, SoftDeleteModel):
    """فاتورة شراء من مورد"""

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='purchase_invoices',
        verbose_name='المورد',
    )
    invoice_number = models.CharField(
        max_length=50,
        unique=True,
        verbose_name='رقم الفاتورة',
    )
    date = models.DateField(verbose_name='تاريخ الفاتورة')
    paid_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        verbose_name='المبلغ المدفوع مقدماً',
    )
    notes = models.TextField(blank=True, verbose_name='ملاحظات')

    class Meta:
        verbose_name = 'فاتورة شراء'
        verbose_name_plural = 'فواتير الشراء'
        ordering = ['-date', '-id']

    def __str__(self):
        return f"#{self.invoice_number} - {self.supplier.name}"

    @property
    def total_amount(self):
        return sum(item.line_total for item in self.items.all())

    @property
    def remaining_amount(self):
        return self.total_amount - self.paid_amount

    def create_stock_movements(self):
        """
        إنشاء حركات مخزون (IN) لكل أصناف الفاتورة دفعة واحدة.

        يُستدعى صراحةً من الـ View بعد حفظ الأصناف (formset.save()).
        استخدام bulk_create لتحسين الأداء عند وجود أصناف كثيرة.
        """
        movements = [
            StockMovement(
                movement_type=StockMovement.MovementType.IN,
                product=item.product,
                quantity=item.quantity,
                unit=item.unit,
                reference_model='PurchaseInvoice',
                reference_id=self.pk,
                created_by=self.created_by,
                updated_by=self.updated_by,
            )
            for item in self.items.select_related('product', 'unit')
        ]
        if movements:
            StockMovement.objects.bulk_create(movements)


class PurchaseItem(models.Model):
    """صنف داخل فاتورة الشراء"""

    invoice = models.ForeignKey(
        PurchaseInvoice,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='الفاتورة',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='purchase_items',
        verbose_name='المنتج',
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        verbose_name='الكمية',
    )
    unit = models.ForeignKey(
        Unit,
        on_delete=models.PROTECT,
        related_name='purchase_items',
        verbose_name='الوحدة',
    )
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name='سعر الوحدة',
    )
    alert_threshold = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='حد التنبيه',
        help_text='يتم تحديث حد تنبيه المنتج إذا تم تحديده',
    )

    class Meta:
        verbose_name = 'صنف فاتورة'
        verbose_name_plural = 'أصناف الفواتير'

    def __str__(self):
        return f"{self.product.name} × {self.quantity}"

    @property
    def line_total(self):
        return self.quantity * self.unit_price

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

        # تحديث حد تنبيه المنتج إذا تم تحديده في الفاتورة
        if self.alert_threshold is not None:
            self.product.alert_threshold = self.alert_threshold
            self.product.save(update_fields=['alert_threshold'])


class SupplierPayment(AuditModel):
    """دفعة مدفوعة لمورد - لتسديد الديون"""

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='payments',
        verbose_name='المورد',
    )
    # === إضافة حقل ربط الفاتورة ===
    invoice = models.ForeignKey(
        'PurchaseInvoice',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payments',
        verbose_name='الفاتورة المسددة',
        help_text='اختياري: اتركه فارغاً إذا كانت دفعة عامة للمورد'
    )
    
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name='المبلغ',
    )
    date = models.DateField(verbose_name='تاريخ الدفع')
    notes = TextField(blank=True, verbose_name='ملاحظات')

    class Meta:
        verbose_name = 'دفعة مورد'
        verbose_name_plural = 'دفعات الموردين'
        ordering = ['-date']

    def __str__(self):
        inv_info = f" (فاتورة: {self.invoice.invoice_number})" if self.invoice else ""
        return f"{self.supplier.name} - {self.amount}{inv_info}"