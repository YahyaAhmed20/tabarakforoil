import hashlib
from urllib.parse import quote

from django.db import models
from django.conf import settings


class AuditModel(models.Model):
    """Mixin لتتبع التعديلات تلقائياً"""
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='%(class)s_created',
        verbose_name='أنشأه'
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='%(class)s_updated',
        verbose_name='عدّله'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='آخر تعديل')

    class Meta:
        abstract = True


class SoftDeleteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class SoftDeleteModel(models.Model):
    """Mixin للحذف الناعم - لا يحذف فعلياً"""
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الحذف')
    is_active = models.BooleanField(default=True, verbose_name='نشط')

    objects = SoftDeleteManager()
    all_objects = models.Manager()  # للوصول للسجلات المحذوفة عند الحاجة

    def soft_delete(self, user=None):
        from django.utils import timezone
        self.deleted_at = timezone.now()
        self.is_active = False
        if user:
            self.updated_by = user
        self.save(update_fields=['deleted_at', 'is_active', 'updated_by'])

    def restore(self, user=None):
        self.deleted_at = None
        self.is_active = True
        if user:
            self.updated_by = user
        self.save(update_fields=['deleted_at', 'is_active', 'updated_by'])

    class Meta:
        abstract = True


class Category(AuditModel, SoftDeleteModel):
    name = models.CharField(max_length=100, verbose_name='اسم التصنيف')
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        verbose_name='التصنيف الأب'
    )
    level = models.PositiveIntegerField(default=0, verbose_name='المستوى')  # 0=رئيسي, 1=فرعي...

    class Meta:
        verbose_name = 'تصنيف'
        verbose_name_plural = 'التصنيفات'
        ordering = ['level', 'name']

    def __str__(self):
        if self.parent:
            return f"{self.parent.name} > {self.name}"
        return self.name

    def save(self, *args, **kwargs):
        # حساب المستوى تلقائياً عند الحفظ
        if self.parent:
            self.level = self.parent.level + 1
        else:
            self.level = 0
        super().save(*args, **kwargs)


class Unit(AuditModel, SoftDeleteModel):
    name = models.CharField(max_length=50, unique=True, verbose_name='اسم الوحدة')
    symbol = models.CharField(max_length=10, verbose_name='الرمز')
    conversion_factor = models.DecimalField(
        max_digits=10, decimal_places=4, default=1.0,
        verbose_name='معامل التحويل',
        help_text='كم وحدة أساسية تساوي هذه الوحدة؟ (مثال: الكرتونة = 12 قطعة)'
    )

    class Meta:
        verbose_name = 'وحدة قياس'
        verbose_name_plural = 'وحدات القياس'
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.symbol})"


class Product(AuditModel, SoftDeleteModel):
    sku = models.CharField(max_length=50, unique=True, verbose_name='كود الصنف')
    name = models.CharField(max_length=200, verbose_name='اسم المنتج')
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT,
        related_name='products', verbose_name='التصنيف'
    )
    base_unit = models.ForeignKey(
        Unit, on_delete=models.PROTECT,
        related_name='base_products', verbose_name='الوحدة الأساسية'
    )
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name='سعر التكلفة')
    sale_price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='سعر البيع')
    alert_threshold = models.PositiveIntegerField(
        default=10, verbose_name='حد التنبيه',
        help_text='تنبيه عند وصول المخزون لهذا الرقم'
    )

    class Meta:
        verbose_name = 'منتج'
        verbose_name_plural = 'المنتجات'
        ordering = ['name']

    def __str__(self):
        return f"[{self.sku}] {self.name}"

    @property
    def get_display_image(self):
        """توليد رابط صورة تلقائية بناءً على اسم المنتج"""
        # نستخدم خدمة Placehold.co لأنها سريعة جداً ومستقرة
        # نلون الخلفية بناءً على أول حرف في اسم المنتج لتمييز المنتجات بصرياً
        color_hash = hashlib.md5(self.name.encode('utf-8')).hexdigest()[:6]

        # تقصير الاسم ليظهر في الصورة
        short_name = self.name[:15] + "..." if len(self.name) > 15 else self.name

        # ترميز الاسم لدعم العربية والمسافات والرموز في URL
        encoded_name = quote(short_name, safe='')

        return (
            f"https://placehold.co/300x200/{color_hash}/ffffff"
            f"?text={encoded_name}&font=roboto"
        )
        
        
    @property
    def current_stock(self):
        """حساب المخزون الحالي ديناميكياً بناءً على حركات المخزون"""
        from django.db.models import Sum, Case, When, F, DecimalField
        
        stock = StockMovement.objects.filter(product=self).aggregate(
            total_in=Sum(Case(When(movement_type=StockMovement.MovementType.IN, then=F('quantity')), default=0, output_field=DecimalField())),
            total_out=Sum(Case(When(movement_type=StockMovement.MovementType.OUT, then=F('quantity')), default=0, output_field=DecimalField())),
        )
        return (stock['total_in'] or 0) - (stock['total_out'] or 0)


class Supplier(AuditModel, SoftDeleteModel):
    name = models.CharField(max_length=200, verbose_name='اسم المورد')
    phone = models.CharField(max_length=20, blank=True, verbose_name='رقم الهاتف')
    address = models.TextField(blank=True, verbose_name='العنوان')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')

    class Meta:
        verbose_name = 'مورد'
        verbose_name_plural = 'الموردين'
        ordering = ['name']

    def __str__(self):
        return self.name


class StockMovement(AuditModel):
    """كل حركة مخزون تمر من هنا - لا تعديل يدوي للكميات"""

    class MovementType(models.TextChoices):
        IN = 'IN', 'وارد'
        OUT = 'OUT', 'صادر'
        ADJUST = 'ADJ', 'تسوية جرد'

    movement_type = models.CharField(
        max_length=3, choices=MovementType.choices, verbose_name='نوع الحركة'
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        related_name='stock_movements', verbose_name='المنتج'
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=4, verbose_name='الكمية')
    unit = models.ForeignKey(
        Unit, on_delete=models.PROTECT,
        related_name='stock_movements', verbose_name='الوحدة'
    )
    reference_model = models.CharField(max_length=50, blank=True, verbose_name='نوع المرجع')
    reference_id = models.PositiveIntegerField(null=True, blank=True, verbose_name='رقم المرجع')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')

    class Meta:
        verbose_name = 'حركة مخزون'
        verbose_name_plural = 'حركات المخزون'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', '-created_at']),
            models.Index(fields=['movement_type', '-created_at']),
        ]

    def __str__(self):
        return f"{self.get_movement_type_display()} | {self.product} | {self.quantity} {self.unit}"

    @property
    def base_quantity(self):
        """الكمية محولة للوحدة الأساسية للمقارنة والحساب"""
        return self.quantity * self.unit.conversion_factor