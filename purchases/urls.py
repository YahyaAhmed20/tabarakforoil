from django.urls import path
from . import views

app_name = 'purchases'

urlpatterns = [
    path('invoices/', views.PurchaseInvoiceListView.as_view(), name='invoice_list'),
    path('invoices/add/', views.PurchaseInvoiceCreateView.as_view(), name='invoice_add'),
    path('invoices/<int:pk>/edit/', views.PurchaseInvoiceUpdateView.as_view(), name='invoice_edit'),
    path('invoices/<int:pk>/delete/', views.PurchaseInvoiceDeleteView.as_view(), name='invoice_delete'),

    path('payments/', views.SupplierPaymentListView.as_view(), name='payment_list'),
    path('payments/add/', views.SupplierPaymentCreateView.as_view(), name='payment_add'),
    path('payments/<int:pk>/delete/', views.SupplierPaymentDeleteView.as_view(), name='payment_delete'),
]