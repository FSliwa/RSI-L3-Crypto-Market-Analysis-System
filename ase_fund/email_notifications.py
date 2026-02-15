"""
ASE Fund Email Notification System
Handles SMTP email sending for market alerts, trade notifications, and system status
Configured for 6 users: Filip Sliwa, Tomasz Kwasniewski, and team
"""

import os
import smtplib
import logging
from datetime import datetime
from email.message import EmailMessage
from typing import List, Optional, Dict, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Lista użytkowników do powiadomień
NOTIFICATION_RECIPIENTS = [
    "f.sliwa@nowybankpolski.pl",
    "filipsliwa.business.contact@gmail.com",
    "t.kwasniewski@gmail.com",
    "olofilip16@gmail.com",
    "sky72199csgo@gmail.com",
    "biuro@nowybankpolski.pl"
]

@dataclass
class EmailConfig:
    """Email configuration from environment variables"""
    enabled: bool
    smtp_host: str
    smtp_port: int
    username: str
    password: str
    use_tls: bool
    use_ssl: bool
    from_email: str
    subject_prefix: str

def load_email_config() -> EmailConfig:
    """Load email configuration from environment variables"""
    return EmailConfig(
        enabled=os.getenv('EMAIL_ENABLED', 'true').lower() == 'true',
        smtp_host=os.getenv('SMTP_HOST', 'smtp.gmail.com'),
        smtp_port=int(os.getenv('SMTP_PORT', '587')),
        username=os.getenv('SMTP_USERNAME', ''),
        password=os.getenv('SMTP_PASSWORD', ''),
        use_tls=os.getenv('SMTP_USE_TLS', 'true').lower() == 'true',
        use_ssl=os.getenv('SMTP_USE_SSL', 'false').lower() == 'true',
        from_email=os.getenv('EMAIL_FROM', 'ase-fund@nowybankpolski.pl'),
        subject_prefix=os.getenv('EMAIL_SUBJECT_PREFIX', '[ASE FUND]')
    )

class ASEFundEmailNotifier:
    """Email notification service for ASE Fund trading system"""
    
    def __init__(self):
        self.config = load_email_config()
        self.logger = logging.getLogger(self.__class__.__name__)
        self.recipients = NOTIFICATION_RECIPIENTS
    
    def _create_smtp_connection(self) -> Optional[smtplib.SMTP]:
        """Create and configure SMTP connection"""
        try:
            if not self.config.enabled:
                self.logger.info("Email notifications disabled")
                return None
            
            if not self.config.username or not self.config.password:
                self.logger.warning("SMTP credentials not configured")
                return None
            
            # Use SSL or regular SMTP based on configuration
            if self.config.use_ssl:
                smtp = smtplib.SMTP_SSL(self.config.smtp_host, self.config.smtp_port)
            else:
                smtp = smtplib.SMTP(self.config.smtp_host, self.config.smtp_port)
                
                if self.config.use_tls:
                    smtp.starttls()
            
            smtp.login(self.config.username, self.config.password)
            
            return smtp
            
        except Exception as e:
            self.logger.error("Failed to create SMTP connection", error=str(e))
            return None
    
    def send_email(
        self, 
        to_emails: List[str], 
        subject: str, 
        body: str, 
        html_body: Optional[str] = None,
        priority: str = "normal"
    ) -> bool:
        """Send email notification to specified recipients"""
        try:
            smtp = self._create_smtp_connection()
            if not smtp:
                self.logger.warning("Cannot send email - SMTP not configured")
                return False
            
            msg = EmailMessage()
            msg['From'] = self.config.from_email
            msg['To'] = ', '.join(to_emails)
            msg['Subject'] = f"{self.config.subject_prefix} {subject}"
            
            # Set priority headers
            if priority == "high":
                msg['X-Priority'] = '1'
                msg['Importance'] = 'high'
            
            # Set text content
            msg.set_content(body)
            
            # Add HTML alternative if provided
            if html_body:
                msg.add_alternative(html_body, subtype='html')
            
            smtp.send_message(msg)
            smtp.quit()
            
            self.logger.info("Email sent successfully", 
                           to_count=len(to_emails), subject=subject)
            return True
            
        except Exception as e:
            self.logger.error("Failed to send email", 
                            error=str(e), to=to_emails, subject=subject)
            return False
    
    def send_to_all_users(
        self, 
        subject: str, 
        body: str, 
        html_body: Optional[str] = None,
        priority: str = "normal"
    ) -> bool:
        """Send notification to all configured users"""
        return self.send_email(self.recipients, subject, body, html_body, priority)
    
    def send_market_alert(
        self, 
        symbol: str, 
        signal: str, 
        price: float,
        confidence: float,
        reason: str,
        priority: str = "high"
    ) -> bool:
        """Send market signal alert to all users"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        signal_emoji = "🟢" if signal.upper() == "BUY" else "🔴" if signal.upper() == "SELL" else "🟡"
        subject = f"{signal_emoji} Market Signal: {signal.upper()} {symbol}"
        
        body = f"""
ASE FUND - Market Alert
=======================

⏰ Time: {timestamp}
📊 Symbol: {symbol}
🎯 Signal: {signal.upper()}
💰 Price: ${price:.4f}
📈 Confidence: {confidence:.1f}%

💡 Reason: {reason}

---
ASE Investment Fund - Titan Trading System
"""
        
        signal_color = '#00ff00' if signal.upper() == 'BUY' else '#ff0000' if signal.upper() == 'SELL' else '#ffaa00'
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .container {{ max-width: 600px; margin: 0 auto; border: 2px solid {signal_color}; border-radius: 10px; padding: 20px; }}
                .header {{ background-color: {signal_color}; color: white; padding: 15px; border-radius: 5px; text-align: center; }}
                table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                td {{ padding: 10px; border-bottom: 1px solid #eee; }}
                .label {{ font-weight: bold; width: 40%; }}
                .footer {{ text-align: center; color: #666; font-size: 12px; margin-top: 20px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>{signal_emoji} ASE FUND - Market Alert</h2>
                </div>
                <table>
                    <tr><td class="label">⏰ Time:</td><td>{timestamp}</td></tr>
                    <tr><td class="label">📊 Symbol:</td><td><strong>{symbol}</strong></td></tr>
                    <tr><td class="label">🎯 Signal:</td><td><strong style="color: {signal_color}">{signal.upper()}</strong></td></tr>
                    <tr><td class="label">💰 Price:</td><td>${price:.4f}</td></tr>
                    <tr><td class="label">📈 Confidence:</td><td>{confidence:.1f}%</td></tr>
                    <tr><td class="label">💡 Reason:</td><td>{reason}</td></tr>
                </table>
                <div class="footer">
                    <p>ASE Investment Fund - Titan Trading System</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        return self.send_to_all_users(subject, body, html_body, priority)
    
    def send_trade_execution(
        self, 
        symbol: str, 
        action: str, 
        price: float, 
        quantity: float,
        order_id: str,
        status: str
    ) -> bool:
        """Send trade execution confirmation"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        emoji = "✅" if status == "filled" else "⏳" if status == "pending" else "❌"
        subject = f"{emoji} Trade Executed: {action.upper()} {symbol}"
        
        total_value = price * quantity
        
        body = f"""
ASE FUND - Trade Execution
==========================

⏰ Time: {timestamp}
🔢 Order ID: {order_id}
📊 Symbol: {symbol}
🎯 Action: {action.upper()}
💰 Price: ${price:.4f}
📦 Quantity: {quantity}
💵 Total Value: ${total_value:.2f}
✓ Status: {status.upper()}

---
ASE Investment Fund - Titan Trading System
"""
        
        action_color = '#00ff00' if action.upper() == 'BUY' else '#ff0000'
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .container {{ max-width: 600px; margin: 0 auto; border: 2px solid #333; border-radius: 10px; padding: 20px; }}
                .header {{ background-color: #333; color: white; padding: 15px; border-radius: 5px; text-align: center; }}
                table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                td {{ padding: 10px; border-bottom: 1px solid #eee; }}
                .label {{ font-weight: bold; width: 40%; }}
                .footer {{ text-align: center; color: #666; font-size: 12px; margin-top: 20px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>{emoji} Trade Execution</h2>
                </div>
                <table>
                    <tr><td class="label">⏰ Time:</td><td>{timestamp}</td></tr>
                    <tr><td class="label">🔢 Order ID:</td><td>{order_id}</td></tr>
                    <tr><td class="label">📊 Symbol:</td><td><strong>{symbol}</strong></td></tr>
                    <tr><td class="label">🎯 Action:</td><td><strong style="color: {action_color}">{action.upper()}</strong></td></tr>
                    <tr><td class="label">💰 Price:</td><td>${price:.4f}</td></tr>
                    <tr><td class="label">📦 Quantity:</td><td>{quantity}</td></tr>
                    <tr><td class="label">💵 Total Value:</td><td>${total_value:.2f}</td></tr>
                    <tr><td class="label">✓ Status:</td><td><strong>{status.upper()}</strong></td></tr>
                </table>
                <div class="footer">
                    <p>ASE Investment Fund - Titan Trading System</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        return self.send_to_all_users(subject, body, html_body, "normal")
    
    def send_daily_summary(
        self, 
        date: str,
        total_trades: int,
        total_pnl: float,
        win_rate: float,
        active_positions: int,
        top_performers: List[Dict[str, Any]]
    ) -> bool:
        """Send daily trading summary to all users"""
        
        subject = f"📊 Daily Summary - {date}"
        
        body = f"""
ASE FUND - Daily Trading Summary
================================

📅 Date: {date}
📈 Total Trades: {total_trades}
💰 Total P&L: ${total_pnl:.2f}
🎯 Win Rate: {win_rate:.1f}%
📊 Active Positions: {active_positions}

Top Performers:
"""
        
        for i, performer in enumerate(top_performers[:5], 1):
            body += f"{i}. {performer['symbol']}: ${performer['pnl']:.2f}\n"
        
        body += """
---
ASE Investment Fund - Titan Trading System
"""
        
        pnl_color = '#00ff00' if total_pnl >= 0 else '#ff0000'
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .container {{ max-width: 600px; margin: 0 auto; border: 2px solid #333; border-radius: 10px; padding: 20px; }}
                .header {{ background-color: #1a1a1a; color: white; padding: 15px; border-radius: 5px; text-align: center; }}
                table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                td {{ padding: 10px; border-bottom: 1px solid #eee; }}
                .label {{ font-weight: bold; width: 50%; }}
                .footer {{ text-align: center; color: #666; font-size: 12px; margin-top: 20px; }}
                .performers {{ background-color: #f5f5f5; padding: 15px; border-radius: 5px; margin: 20px 0; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>📊 Daily Trading Summary</h2>
                    <p>{date}</p>
                </div>
                <table>
                    <tr><td class="label">📈 Total Trades:</td><td><strong>{total_trades}</strong></td></tr>
                    <tr><td class="label">💰 Total P&L:</td><td><strong style="color: {pnl_color}; font-size: 18px">${total_pnl:.2f}</strong></td></tr>
                    <tr><td class="label">🎯 Win Rate:</td><td>{win_rate:.1f}%</td></tr>
                    <tr><td class="label">📊 Active Positions:</td><td>{active_positions}</td></tr>
                </table>
                <div class="performers">
                    <h3>🏆 Top Performers:</h3>
                    <ol>
        """
        
        for performer in top_performers[:5]:
            performer_color = '#00ff00' if performer['pnl'] >= 0 else '#ff0000'
            html_body += f"<li><strong>{performer['symbol']}</strong>: <span style='color: {performer_color}'>${performer['pnl']:.2f}</span></li>"
        
        html_body += """
                    </ol>
                </div>
                <div class="footer">
                    <p>ASE Investment Fund - Titan Trading System</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        return self.send_to_all_users(subject, body, html_body, "normal")
    
    def send_system_alert(
        self, 
        alert_type: str, 
        message: str, 
        severity: str = "warning",
        details: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Send system alert notification"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        emoji_map = {
            "info": "ℹ️",
            "warning": "⚠️",
            "error": "❌",
            "critical": "🚨"
        }
        emoji = emoji_map.get(severity.lower(), "ℹ️")
        
        subject = f"{emoji} System Alert: {alert_type}"
        
        body = f"""
ASE FUND - System Alert
=======================

⏰ Time: {timestamp}
🔔 Type: {alert_type}
⚠️ Severity: {severity.upper()}
💬 Message: {message}
"""
        
        if details:
            body += "\n📋 Details:\n"
            for key, value in details.items():
                body += f"  • {key}: {value}\n"
        
        body += """
---
ASE Investment Fund - Titan Trading System
"""
        
        severity_colors = {
            "info": "#3498db",
            "warning": "#f39c12",
            "error": "#e74c3c",
            "critical": "#c0392b"
        }
        color = severity_colors.get(severity.lower(), "#3498db")
        
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .container {{ max-width: 600px; margin: 0 auto; border: 2px solid {color}; border-radius: 10px; padding: 20px; }}
                .header {{ background-color: {color}; color: white; padding: 15px; border-radius: 5px; text-align: center; }}
                .content {{ margin: 20px 0; }}
                .detail {{ background-color: #f5f5f5; padding: 10px; margin: 10px 0; border-radius: 5px; }}
                .footer {{ text-align: center; color: #666; font-size: 12px; margin-top: 20px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>{emoji} System Alert</h2>
                </div>
                <div class="content">
                    <p><strong>⏰ Time:</strong> {timestamp}</p>
                    <p><strong>🔔 Type:</strong> {alert_type}</p>
                    <p><strong>⚠️ Severity:</strong> <span style="color: {color}; font-weight: bold">{severity.upper()}</span></p>
                    <p><strong>💬 Message:</strong> {message}</p>
        """
        
        if details:
            html_body += "<div class='detail'><h4>📋 Details:</h4><ul>"
            for key, value in details.items():
                html_body += f"<li><strong>{key}:</strong> {value}</li>"
            html_body += "</ul></div>"
        
        html_body += """
                </div>
                <div class="footer">
                    <p>ASE Investment Fund - Titan Trading System</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        priority = "high" if severity in ["error", "critical"] else "normal"
        return self.send_to_all_users(subject, body, html_body, priority)
    
    def send_test_email(self) -> bool:
        """Send test email to verify configuration"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        subject = "🔧 Test Email - System Check"
        
        body = f"""
ASE FUND - Test Email
=====================

⏰ Time: {timestamp}
✅ Email system is working correctly!

This is a test message to verify email notifications are configured properly.

Configured recipients:
"""
        
        for i, email in enumerate(self.recipients, 1):
            body += f"{i}. {email}\n"
        
        body += """
---
ASE Investment Fund - Titan Trading System
"""
        
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .container {{ max-width: 600px; margin: 0 auto; border: 2px solid #27ae60; border-radius: 10px; padding: 20px; }}
                .header {{ background-color: #27ae60; color: white; padding: 15px; border-radius: 5px; text-align: center; }}
                .content {{ margin: 20px 0; }}
                .recipients {{ background-color: #f5f5f5; padding: 15px; border-radius: 5px; margin: 20px 0; }}
                .footer {{ text-align: center; color: #666; font-size: 12px; margin-top: 20px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>🔧 Test Email - System Check</h2>
                </div>
                <div class="content">
                    <p><strong>⏰ Time:</strong> {timestamp}</p>
                    <p style="color: #27ae60; font-size: 18px; font-weight: bold">✅ Email system is working correctly!</p>
                    <p>This is a test message to verify email notifications are configured properly.</p>
                    <div class="recipients">
                        <h4>📧 Configured Recipients:</h4>
                        <ol>
        """
        
        for email in self.recipients:
            html_body += f"<li>{email}</li>"
        
        html_body += """
                        </ol>
                    </div>
                </div>
                <div class="footer">
                    <p>ASE Investment Fund - Titan Trading System</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        return self.send_to_all_users(subject, body, html_body, "normal")


# Convenience function for quick notifications
def send_quick_alert(message: str, severity: str = "info"):
    """Quick helper to send system alert"""
    notifier = ASEFundEmailNotifier()
    return notifier.send_system_alert("Quick Alert", message, severity)
