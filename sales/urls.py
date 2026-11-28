from django.urls import path
from . import views

app_name = 'sales'

urlpatterns = [
    path('shift/start/', views.ShiftCreateView.as_view(), name='shift_start'),
    path('shift/list/', views.ShiftListView.as_view(), name='shift_list'),
    path('shift/<int:pk>/close/', views.ShiftCloseView.as_view(), name='shift_close'),
    
    path('pos/', views.POSView.as_view(), name='pos'),
    path('sale/add/', views.SaleCreateView.as_view(), name='sale_add'),
    path('reports/', views.ReportsView.as_view(), name='reports'),
    path('customers/', views.CustomerListView.as_view(), name='customer_list'),
    path('customers/add/', views.CustomerCreateView.as_view(), name='customer_add'),
    path('debts/', views.CustomerDebtsView.as_view(), name='customer_debts'),
    path('debts/<int:pk>/pay/', views.CustomerPaymentView.as_view(), name='customer_pay'),
    path('api/customer/add/', views.CustomerQuickAddView.as_view(), name='customer_quick_add'),
    path('shift/<int:pk>/', views.ShiftDetailView.as_view(), name='shift_detail'),
    path('reports/financial/', views.FinancialReportsView.as_view(), name='financial_reports'),
    path('buyers-log/', views.BuyersLogView.as_view(), name='buyers_log'),
    path('reports/comprehensive/', views.ComprehensiveReportsView.as_view(), name='comprehensive_reports'),
    path('invoice/<int:pk>/delete/', views.SaleInvoiceDeleteView.as_view(), name='invoice_delete'),


]