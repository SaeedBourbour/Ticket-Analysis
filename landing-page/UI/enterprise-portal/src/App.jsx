import React, { useState, useEffect } from 'react';
import Sidebar from './components/Sidebar';
import DashboardTab from './components/DashboardTab';
import ServicePortalTab from './components/ServicePortalTab';
import PowerBiTab from './components/PowerBiTab';
import Login from './components/login';
import Register from './components/Register';
import './styles/theme.css';

const translations = {
    en: {
        nav_dashboard: "Dashboard",
        nav_service_portal: "Service Portal",
        nav_reports: "Infra Reports",
        sso_label: "Security SSO User:",
        dash_title: "Infrastructure Health & Overview",
        dash_subtitle: "Real-time telemetry and resource allocation metrics.",
        card_risk: "State of Risk",
        card_risk_sub: "Threat matrix",
        card_projects: "State of Projects",
        card_projects_sub: "Infrastructure sprint",
        card_tickets: "Physical Servers",
        card_tasks: "Active VMs",
        badge_active: "Active",
        badge_pending: "Pending",
        sp_title: "Enterprise Service Portal Catalog",
        btn_open: "Open Portal ↗",
        pb_title: "Power BI Dashboards & Reports",
        th_report_title: "Dashboard / Report Title",
        th_description: "Description",
        th_action: "Action / Link",
        footer_text: "Infrastructure Portal • Enterprise Operations Engine v4.1",
        desc_sdm: "Service Desk & Incident Management Portal",
        desc_irm: "Infrastructure Resource Manager",
        desc_dcim: "Data Center Infrastructure Management",
        desc_mcatalog: "Module & Microservice Registry",
        desc_powerbi: "Enterprise Business Intelligence Suite",
        desc_dc: "Facility & Environmental Operations",
        desc_jira: "Issue & Bug Tracking Platform",
        desc_iprocess: "HR & Security Workflow Desk",
        itsm_summary_title: "ITSM Tickets Summary",
        running_tasks_label: "Running Tickets (Active)",
        created_tickets_label: "Created by You",
        pending_tickets_label: "Assigned in Your Box",
        running_tickets_title: "Your Current Running Tickets",
        th_ticket_id: "Ticket ID",
        th_title: "Title",
        th_category: "Category",
        th_status: "Status",
        no_tickets: "No active tickets found.",
        btn_close: "Close",
        // کلیدهای بخش ورود و لاگین
        login_title: "Enterprise Portal",
        login_subtitle: "Please sign in with your corporate account",
        username_label: "Username",
        password_label: "Password",
        login_btn: "Sign In ➔",
        loading_text: "Loading...",
        goto_register: "Don't have an account? Register",
        login_error_default: "Invalid username or password.",
        server_error: "Error connecting to the backend server.",
        register_title: "Portal Registration",
        register_subtitle: "Create a new corporate account",
        fullname_label: "Full Name",
        register_btn: "Register Corporate Account ➔",
        loading_register: "Registering...",
        goto_login: "Already have an account? Sign in",
        register_success: "✅ Registration successful. Please sign in.",
        register_error: "Error registering information",    
        pb_subtitle: "List of reports and dashboards assigned to your user account",
        no_reports: "No reports found for your account.",
        watch_PS: "see phisycal servers",
        watch_VM: "see virtual machines",
        menu_logout:"logout"
    },
    fa: {
        nav_dashboard: "داشبورد",
        nav_service_portal: "پرتال سرویس‌ها",
        nav_reports: "گزارش‌های زیرساخت",
        sso_label: "کاربر احراز هویت (SSO):",
        dash_title: "سلامت و نمای کلی زیرساخت",
        dash_subtitle: "داده‌های تله‌متری آنی و وضعیت تخصیص منابع.",
        card_risk: "وضعیت ریسک",
        card_risk_sub: "ماتریس تهدیدات امنیتی",
        card_projects: "وضعیت پروژه‌ها",
        card_projects_sub: "اسپرینت فعال زیرساخت",
        card_tickets: "سرورهای فیزیکی",
        card_tasks: "ماشین‌های مجازی فعال",
        badge_active: "فعال",
        badge_pending: "در انتظار",
        sp_title: "کاتالوگ جامع پرتال سرویس‌های سازمانی",
        btn_open: "ورود به پرتال ↗",
        pb_title: "داشبوردها و گزارش‌های هوش تجاری",
        th_report_title: "عنوان داشبورد / گزارش",
        th_description: "توضیحات",
        th_action: "عملیات / لینک",
        footer_text: "پرتال زیرساخت • موتور عملیات سازمانی نسخه ۴.۱",
        desc_sdm: "پرتال میز خدمت و مدیریت بروز حوادث",
        desc_irm: "مدیر منابع زیرساخت شبکه و سرور",
        desc_dcim: "مدیریت زیرساخت مرکز داده (دیتاسنتر)",
        desc_mcatalog: "ثبت‌نام ماژول‌ها و ریزسرویس‌های سازمانی",
        desc_powerbi: "مجموعه هوش تجاری و گزارش‌های پیشرفته",
        desc_dc: "عملیات تاسیسات و پایش محیطی دیتاسنتر",
        desc_jira: "پلتفرم ردیابی خطاها و مدیریت تسک‌ها",
        desc_iprocess: "میز کار جریان کار (Workflow) منابع انسانی و امنیت",
        itsm_summary_title: "خلاصه وضعیت تیکت‌های ITSM",
        running_tasks_label: "تیکت‌های در حال اجرا (Active)",
        created_tickets_label: "ثبت‌شده توسط شما",
        pending_tickets_label: "ارجاع‌شده به کارتابل شما",
        running_tickets_title: "تیکت‌های جاری شما",
        th_ticket_id: "شناسه تیکت",
        th_title: "عنوان",
        th_category: "دسته‌بندی",
        th_status: "وضعیت",
        no_tickets: "هیچ تیکت فعالی یافت نشد.",
        btn_close: "بستن",
        // کلیدهای بخش ورود و لاگین
        login_title: "پرتال جامع سازمانی",
        login_subtitle: "لطفاً با حساب کاربری سازمانی خود وارد شوید",
        username_label: "نام کاربری (Username)",
        password_label: "رمز عبور (Password)",
        login_btn: "ورود به پرتال ➔",
        loading_text: "در حال بررسی...",
        goto_register: "حساب کاربری ندارید؟ ثبت‌نام کنید",
        login_error_default: "نام کاربری یا رمز عبور اشتباه است.",
        server_error: "خطا در ارتباط با سرور بک‌اند.",
        register_title: "ثبت‌نام در پرتال",
        register_subtitle: "ایجاد حساب کاربری سازمانی جدید",
        fullname_label: "نام کامل (Full Name)",
        register_btn: "ثبت‌نام حساب سازمانی ➔",
        loading_register: "در حال ثبت‌نام...",
        goto_login: "حساب کاربری دارید؟ وارد شوید",
        register_success: "✅ ثبت‌نام با موفقیت انجام شد. اکنون وارد شوید.",
        register_error: "خطا در ثبت‌نام اطلاعات",
        pb_subtitle: "لیست گزارش‌ها و داشبوردهایی که به حساب کاربری شما اختصاص یافته است",
        no_reports: "هیچ گزارشی برای حساب کاربری شما یافت نشد.",
        watch_PS: "مشاهده سرورهای فیزیکی",
        watch_VM: "مشاهده ماشین‌های مجازی "
    }
};

export default function App() {
    const [user, setUser] = useState(null);
    const [isRegistering, setIsRegistering] = useState(false); 
    const [activeTab, setActiveTab] = useState('dashboard');
    const [isCollapsed, setIsCollapsed] = useState(false);
    const [theme, setTheme] = useState('light');
    const [currentLang, setCurrentLang] = useState('en');
const [selectedUser, setSelectedUser] = useState(user?.username || 's.valizadeh');    

    const [dashboardData, setDashboardData] = useState({ state_of_risk: null, state_of_projects: null, total_tickets: '-', total_tasks: '-' });
    const [pbData, setPbData] = useState([]);

    const t = translations[currentLang];

    const toggleTheme = () => {
        const newTheme = theme === 'light' ? 'dark' : 'light';
        setTheme(newTheme);
        document.documentElement.setAttribute('data-theme', newTheme);
    };

    const toggleLanguage = () => {
        const newLang = currentLang === 'en' ? 'fa' : 'en';
        setCurrentLang(newLang);
        document.documentElement.setAttribute('dir', newLang === 'fa' ? 'rtl' : 'ltr');
        document.documentElement.setAttribute('lang', newLang);
    };

    useEffect(() => {
        async function loadData() {
            try {
                const resDash = await fetch(`http://localhost:5000/api/dashboard?user=${selectedUser}`);
                const dash = await resDash.json();
                setDashboardData(dash);
            } catch (e) {
                console.log("Dashboard API loading error:", e);
            }

            try {
const resPB = await fetch(`http://localhost:5000/api/powerbi?user=${selectedUser}`);
                const pb = await resPB.json();
                setPbData(pb);
            } catch (e) {
                console.log("PowerBI API loading error:", e);
            }
        }
        loadData();
    }, [selectedUser]);

    useEffect(() => {
        // چک کردن اینکه آیا کاربر قبلاً لاگین کرده است یا خیر
        const savedUser = localStorage.getItem('sso_user');
        if (savedUser) {
            setUser(JSON.parse(savedUser));
        }
    }, []);

    useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.setAttribute('dir', currentLang === 'fa' ? 'rtl' : 'ltr');
}, [theme, currentLang]);

useEffect(() => {
    async function loadData() {
        const currentUsername = user?.username || selectedUser;
        try {
            const resDash = await fetch(`http://localhost:5000/api/dashboard?user=${currentUsername}`);
            const dash = await resDash.json();
            setDashboardData(dash);
        } catch (e) {
            console.log("Dashboard API loading error:", e);
        }

        try {
            const resPB = await fetch(`http://localhost:5000/api/powerbi?user=${currentUsername}`);
            const pb = await resPB.json();
            setPbData(pb);
        } catch (e) {
            console.log("PowerBI API loading error:", e);
        }
    }
    loadData();
}, [user, selectedUser]);

    if (!user) {
        if (isRegistering) {
            return (
                <Register 
                    onRegisterSuccess={() => setIsRegistering(false)} 
                    t={translations[currentLang]} 
                    currentLang={currentLang} 
                    onToggleLang={toggleLanguage}
                    onSwitchToLogin={() => setIsRegistering(false)}
                />
            );
        }
        return <Login onLoginSuccess={(userData) => setUser(userData)} t={translations[currentLang]} 
            currentLang={currentLang} 
            onToggleLang={toggleLanguage}
            onSwitchToRegister={() => setIsRegistering(true)}/>;
        }



    return (
        <div className="flex h-screen overflow-hidden">
            <div className="liquid-bg"></div>

            <Sidebar 
                activeTab={activeTab} 
                setActiveTab={setActiveTab} 
                isCollapsed={isCollapsed} 
                setIsCollapsed={setIsCollapsed} 
                theme={theme} 
                toggleTheme={toggleTheme} 
                currentLang={currentLang} 
                toggleLanguage={toggleLanguage} 
                selectedUser={selectedUser} 
                setSelectedUser={setSelectedUser} 
                t={t} 
                currentUser={user}
                onLogout={() => {
                    localStorage.removeItem('sso_user');
                    setUser(null);
                }}

            />

            <main className="flex-1 m-4 ml-0 p-8 glass rounded-3xl z-10 flex flex-col justify-between relative overflow-y-auto">
                <div className="space-y-5 relative">
                    {activeTab === 'dashboard' && <DashboardTab dashboardData={dashboardData} t={t} />}
                    {activeTab === 'service-portal' && <ServicePortalTab t={translations[currentLang]} currentUser={user} />}
                    {activeTab === 'pb' && <PowerBiTab pbData={pbData} t={t} />}
                </div>
                
                <div className="text-center text-xs text-slate-400 pt-3 border-t border-current/20 mt-4">
                    {t.footer_text}
                </div>
            </main>
        </div>
    );
}
