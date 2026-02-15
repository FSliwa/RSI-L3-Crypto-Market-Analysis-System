"""
Email Notifier Module for TITAN V3 ASE Fund
Sends high-confidence signal alerts via Resend API
"""

import os
import logging
from typing import Dict, Any, Optional
from datetime import datetime
import requests

logger = logging.getLogger("ASEFundEmailNotifier")


class EmailNotifier:
    """
    Sends email notifications for high-confidence trading signals
    """
    
    def __init__(self):
        self.resend_api_key = os.getenv("RESEND_API_KEY")
        self.recipient_email = "filipsliwa.business.contact@gmail.com"
        self.from_email = "TITAN V3 ASE Fund <alerts@notifications.filipsliwa.dev>"
        self.api_url = "https://api.resend.com/emails"
        
        if not self.resend_api_key:
            logger.warning("⚠️ RESEND_API_KEY not set - email notifications disabled")
        else:
            logger.info(f"✅ Email notifier initialized - alerts to {self.recipient_email}")
    
    def send_high_confidence_alert(
        self,
        symbol: str,
        signal: str,
        confidence: float,
        entry_price: float,
        take_profit: Optional[float] = None,
        stop_loss: Optional[float] = None,
        analysis_summary: Optional[str] = None,
        additional_data: Optional[Dict[str, Any]] = None
    ) -> bool:
        """
        Send email alert for high-confidence signal
        
        Args:
            symbol: Trading pair (e.g., "BTC/USDT")
            signal: "BUY" or "SELL"
            confidence: Confidence score (0-100)
            entry_price: Recommended entry price
            take_profit: Take profit level
            stop_loss: Stop loss level
            analysis_summary: Brief analysis text
            additional_data: Extra metrics to include
            
        Returns:
            bool: True if email sent successfully
        """
        
        if not self.resend_api_key:
            logger.debug("Email notifications disabled - skipping alert")
            return False
        
        try:
            # Format timestamp
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC")
            
            # Build email body
            html_body = self._build_html_email(
                symbol=symbol,
                signal=signal,
                confidence=confidence,
                entry_price=entry_price,
                take_profit=take_profit,
                stop_loss=stop_loss,
                timestamp=timestamp,
                analysis_summary=analysis_summary,
                additional_data=additional_data
            )
            
            # Build subject
            emoji = "🚀" if signal == "BUY" else "📉"
            subject = f"{emoji} TITAN V3 Alert: {signal} {symbol} - {confidence:.1f}% Confidence"
            
            # Send via Resend API
            response = requests.post(
                self.api_url,
                headers={
                    "Authorization": f"Bearer {self.resend_api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "from": self.from_email,
                    "to": [self.recipient_email],
                    "subject": subject,
                    "html": html_body
                },
                timeout=10
            )
            
            if response.status_code in [200, 201]:
                logger.info(f"📧 Email alert sent: {signal} {symbol} @ {confidence:.1f}%")
                return True
            else:
                logger.error(f"❌ Resend API error {response.status_code}: {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Failed to send email alert: {e}")
            return False
    
    def _build_html_email(
        self,
        symbol: str,
        signal: str,
        confidence: float,
        entry_price: float,
        take_profit: Optional[float],
        stop_loss: Optional[float],
        timestamp: str,
        analysis_summary: Optional[str],
        additional_data: Optional[Dict[str, Any]]
    ) -> str:
        """Build HTML email body"""
        
        # Signal color
        signal_color = "#10b981" if signal == "BUY" else "#ef4444"
        signal_emoji = "🚀" if signal == "BUY" else "📉"
        
        # Calculate risk/reward if possible
        risk_reward_html = ""
        if take_profit and stop_loss and entry_price:
            if signal == "BUY":
                risk = entry_price - stop_loss
                reward = take_profit - entry_price
            else:
                risk = stop_loss - entry_price
                reward = entry_price - take_profit
            
            if risk > 0:
                rr_ratio = reward / risk
                risk_reward_html = f"""
                <tr>
                    <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>Risk/Reward:</strong></td>
                    <td style="padding: 8px; border-bottom: 1px solid #e5e7eb; color: #10b981;">
                        1:{rr_ratio:.2f}
                    </td>
                </tr>
                """
        
        # Additional data section
        additional_html = ""
        if additional_data:
            rows = []
            for key, value in additional_data.items():
                if isinstance(value, float):
                    formatted_value = f"{value:.2f}"
                elif isinstance(value, dict):
                    formatted_value = str(value)
                else:
                    formatted_value = str(value)
                    
                rows.append(f"""
                <tr>
                    <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>{key}:</strong></td>
                    <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;">{formatted_value}</td>
                </tr>
                """)
            
            if rows:
                additional_html = f"""
                <h3 style="color: #374151; margin-top: 24px;">Additional Metrics</h3>
                <table style="width: 100%; border-collapse: collapse; margin-top: 12px;">
                    {"".join(rows)}
                </table>
                """
        
        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
        </head>
        <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background-color: #f9fafb; margin: 0; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto; background-color: #ffffff; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">
                
                <!-- Header -->
                <div style="background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); padding: 24px; border-radius: 8px 8px 0 0;">
                    <h1 style="color: #ffffff; margin: 0; font-size: 24px;">
                        {signal_emoji} TITAN V3 ASE Fund Alert
                    </h1>
                    <p style="color: #e5e7eb; margin: 8px 0 0 0; font-size: 14px;">
                        High-Confidence Signal Detected
                    </p>
                </div>
                
                <!-- Main Content -->
                <div style="padding: 24px;">
                    
                    <!-- Signal Badge -->
                    <div style="text-align: center; margin-bottom: 24px;">
                        <span style="display: inline-block; background-color: {signal_color}; color: #ffffff; padding: 12px 32px; border-radius: 24px; font-size: 18px; font-weight: bold;">
                            {signal} {symbol}
                        </span>
                    </div>
                    
                    <!-- Confidence Score -->
                    <div style="background-color: #f3f4f6; padding: 16px; border-radius: 8px; text-align: center; margin-bottom: 24px;">
                        <div style="font-size: 14px; color: #6b7280; margin-bottom: 4px;">Confidence Score</div>
                        <div style="font-size: 36px; font-weight: bold; color: #10b981;">{confidence:.1f}%</div>
                    </div>
                    
                    <!-- Trading Details -->
                    <h3 style="color: #374151; margin-bottom: 12px;">Trading Details</h3>
                    <table style="width: 100%; border-collapse: collapse; margin-bottom: 24px;">
                        <tr>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>Entry Price:</strong></td>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;">${entry_price:,.2f}</td>
                        </tr>
                        {"" if not take_profit else f'''
                        <tr>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>Take Profit:</strong></td>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb; color: #10b981;">${take_profit:,.2f}</td>
                        </tr>
                        '''}
                        {"" if not stop_loss else f'''
                        <tr>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>Stop Loss:</strong></td>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb; color: #ef4444;">${stop_loss:,.2f}</td>
                        </tr>
                        '''}
                        {risk_reward_html}
                        <tr>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;"><strong>Timestamp:</strong></td>
                            <td style="padding: 8px; border-bottom: 1px solid #e5e7eb;">{timestamp}</td>
                        </tr>
                    </table>
                    
                    {"" if not analysis_summary else f'''
                    <h3 style="color: #374151; margin-bottom: 12px;">Analysis Summary</h3>
                    <div style="background-color: #f9fafb; padding: 16px; border-radius: 8px; border-left: 4px solid {signal_color}; margin-bottom: 24px;">
                        <p style="margin: 0; color: #4b5563; line-height: 1.6;">
                            {analysis_summary}
                        </p>
                    </div>
                    '''}
                    
                    {additional_html}
                    
                </div>
                
                <!-- Footer -->
                <div style="background-color: #f9fafb; padding: 16px 24px; border-radius: 0 0 8px 8px; border-top: 1px solid #e5e7eb;">
                    <p style="margin: 0; font-size: 12px; color: #6b7280; text-align: center;">
                        This is an automated alert from TITAN V3 ASE Fund<br>
                        <strong>⚠️ Trading carries risk - Always do your own research</strong>
                    </p>
                </div>
                
            </div>
        </body>
        </html>
        """
        
        return html


# Global instance
_email_notifier = None


def get_email_notifier() -> EmailNotifier:
    """Get or create global email notifier instance"""
    global _email_notifier
    if _email_notifier is None:
        _email_notifier = EmailNotifier()
    return _email_notifier
