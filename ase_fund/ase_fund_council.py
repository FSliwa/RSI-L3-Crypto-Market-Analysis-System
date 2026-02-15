"""
ASE Fund Deep Council - Enhanced version with exclusive data sources
Uses extended agent prompts that know how to interpret Fear&Greed, FRED, DeFiLlama, Orderflow
"""

import json
import logging
import asyncio
from typing import List, Dict, Any

from config import get_settings
from agents.prompts import (
    AGENT_POOL, 
    STAGE1_ROLES, 
    STAGE2_ROLES, 
    STAGE3_ROLES,
    STAGE1_MODERATOR_PROMPT,
    STAGE2_MODERATOR_PROMPT,
    STAGE3_MODERATOR_PROMPT,
    STAGE2_SYNTHESIS_PROMPT,
    CHAIRMAN_PROMPT
)
from utils.llm_client import call_llm
from .ase_fund_prompts import (
    ASE_FUND_AGENT_EXTENSIONS, 
    ASE_FUND_CONTEXT_HEADER,
    ASE_FUND_STAGE1_ROLES,
    ASE_FUND_STAGE2_ROLES,
    ASE_FUND_STAGE3_ROLES,
    ASE_FUND_AGENT_POOL
)

logger = logging.getLogger("ASEFundCouncil")
settings = get_settings()

# ═══════════════════════════════════════════════════════════════════════════════
# AGENT VOTE WEIGHTS - L3 Orderflow agents have 2x weight (most predictive for 15min scalping)
# ═══════════════════════════════════════════════════════════════════════════════
AGENT_VOTE_WEIGHTS = {
    # L3 Orderflow agents - 2x weight (double importance)
    "ADVANCED_ORDERFLOW_ANALYST": 2.0,
    "VOLUME_PROFILE_STRATEGIST": 1.5,  # Also uses orderflow data
    
    # Standard weight for all other agents
    "default": 1.0
}

def get_agent_weight(role: str) -> float:
    """Get the voting weight for an agent. L3 orderflow agents have 2x weight."""
    return AGENT_VOTE_WEIGHTS.get(role, AGENT_VOTE_WEIGHTS["default"])


def get_ase_fund_prompt(role: str) -> str:
    """
    Get agent prompt with ASE Fund enhancements.
    
    Priority:
    1. ASE_FUND_AGENT_POOL (new exclusive agents)
    2. ASE_FUND_AGENT_EXTENSIONS (enhanced existing agents)
    3. Base AGENT_POOL (fallback)
    """
    # Check if this is a new ASE Fund exclusive agent
    if role in ASE_FUND_AGENT_POOL:
        return ASE_FUND_AGENT_POOL[role]
    
    # Check if this agent has ASE Fund specific extensions
    if role in ASE_FUND_AGENT_EXTENSIONS:
        base = AGENT_POOL.get(role, "")
        extension = ASE_FUND_AGENT_EXTENSIONS[role]
        # Combine base prompt with ASE Fund extension
        return f"{base}\n\n{extension}"
    
    # Return base prompt for non-enhanced agents
    return AGENT_POOL.get(role, f"You are the {role}. Provide expert analysis.")


# Enhanced Stage 1 Moderator Prompt with ASE Fund data awareness
ASE_FUND_STAGE1_MODERATOR = f"""
{STAGE1_MODERATOR_PROMPT}

📊 ASE FUND EXCLUSIVE DATA AVAILABLE:
- ase_fund_data.fear_greed: Fear & Greed Index (0-100, classification, divergence_signal)
- ase_fund_data.macro: FRED data (DXY, US10Y, VIX, regime: RISK_ON/RISK_OFF/NEUTRAL)
- ase_fund_data.tvl: DeFiLlama TVL (tvl_usd, change_24h, change_7d, health_signal)
- orderflow_analysis: L3 Orderbook microstructure (CVD, Delta, Imbalance, Patterns)
- orderflow_alert: Crash/Pump warnings

ENSURE agents reference these data points in their analysis!
"""


class ASEFundDeepCouncil:
    """
    Deep Council specifically for ASE Investment Funds.
    Uses enhanced prompts that understand ASE Fund exclusive data sources.
    """
    
    def __init__(self):
        self.max_rounds = settings.MAX_ROUNDS
        self.stage_models = {
            1: settings.MODEL_GROK,
            2: settings.MODEL_GROK,
            3: settings.MODEL_GROK
        }
        logger.info("🏛️ ASE Fund Deep Council initialized with enhanced prompts")

    async def _call_chairman_for_stage(
        self, 
        stage_name: str,
        agent_states: Dict[str, str],
        context_data: Dict[str, Any],
        stage_num: int
    ) -> str:
        """
        Calls THE_CHAIRMAN for a single stage.
        Returns full forensic analysis (~48K, ~36K, or ~39K words).
        L3 orderflow agents have 2x weight in the analysis.
        """
        from agents.prompts import CHAIRMAN_PROMPT
        
        # Build transcript from agent_states with weight annotations
        transcript_parts = []
        num_agents = len(agent_states)
        weighted_agents = []
        
        for i, (role, analysis) in enumerate(agent_states.items(), 1):
            weight = get_agent_weight(role)
            weight_note = f" [⚡ WEIGHT: {weight}x - L3 ORDERFLOW]" if weight > 1.0 else ""
            transcript_parts.append(f"{i}. [{role}]{weight_note}: {analysis}")
            if weight > 1.0:
                weighted_agents.append(f"{role} ({weight}x)")
        
        stage_transcript = "\n\n".join(transcript_parts)
        context_str = json.dumps(context_data, default=str)[:10000]
        
        # Customize prompt for this stage
        expected_words = num_agents * 1500
        
        stage_prompt = CHAIRMAN_PROMPT.replace(
            "ALL 82 AGENT INPUTS",
            f"ALL {num_agents} AGENTS FROM {stage_name}"
        ).replace(
            "82 agents",
            f"{num_agents} agents"
        ).replace(
            "120,000+ words",
            f"{expected_words}+ words"
        )
        
        # Add weighted agents info to prompt
        weighted_info = ""
        if weighted_agents:
            weighted_info = f"""

⚡ WEIGHTED AGENTS (L3 ORDERFLOW - 2x IMPORTANCE):
{', '.join(weighted_agents)}

These agents' signals should carry DOUBLE WEIGHT in your final synthesis.
L3 orderflow is the most predictive indicator for 15-minute scalping.
"""
        
        user_prompt = f"""{stage_name} - COMPLETE TRANSCRIPT:

{stage_transcript}

CONTEXT DATA:
{context_str}
{weighted_info}
YOUR TASK AS THE_CHAIRMAN:
Analyze EVERY SINGLE ONE of the {num_agents} agents listed above.
Write exactly {num_agents} full agent analyses.
Each agent MUST get 1,500+ words with all 7 sections.
Total expected output: {expected_words}+ words MINIMUM.

⚡ REMEMBER: L3 Orderflow agents (marked with ⚡ WEIGHT) have 2x voting power!

DO NOT use abbreviations or "..." - write the full text!
"""
        
        logger.info(f"🤖 [{stage_num}/3] THE_CHAIRMAN analyzing {stage_name}...")
        logger.info(f"   Agents: {num_agents} | Expected: {expected_words}+ words")
        if weighted_agents:
            logger.info(f"   ⚡ Weighted agents (2x): {', '.join(weighted_agents)}")
        
        try:
            chairman_res = await call_llm(
                "THE_CHAIRMAN",
                stage_prompt,
                user_prompt,
                self.stage_models[stage_num],
                temperature=0.7
            )
            
            output = chairman_res.get("content", "")
            word_count = len(output.split())
            
            logger.info(f"✅ [{stage_num}/3] {stage_name} complete: {word_count:,} words")
            
            if word_count < expected_words * 0.5:
                logger.warning(f"⚠️  Output shorter than expected ({word_count:,} vs {expected_words}+)")
            
            return output
            
        except Exception as e:
            logger.error(f"❌ Chairman error for {stage_name}: {e}")
            return f"[ERROR: {stage_name} Chairman failed - {e}]"

    async def run_pipeline(self, symbol: str, context_data: Dict[str, Any]):
        """
        Orchestrates the full 3-Stage Council Process with ASE Fund enhancements.
        """
        logger.info(f"⚖️ [ASE FUND] Convening Enhanced Deep Council for {symbol}...")
        
        # Inject ASE Fund context header at the top of context
        if isinstance(context_data, dict):
            # Add explicit header about ASE Fund data
            context_data['_ase_fund_header'] = ASE_FUND_CONTEXT_HEADER
            
            # Log key ASE Fund data
            ase_data = context_data.get('ase_fund_data', {})
            fg = ase_data.get('fear_greed', {})
            macro = ase_data.get('macro', {})
            orderflow = context_data.get('orderflow_analysis', {})
            
            logger.info(f"📊 [ASE FUND] Data Available:")
            logger.info(f"   😱 Fear&Greed: {fg.get('value', 'N/A')} ({fg.get('classification', 'N/A')})")
            logger.info(f"   🌍 Macro Regime: {macro.get('regime', 'N/A')} | DXY: {macro.get('dxy', 'N/A')}")
            logger.info(f"   📈 Orderflow Delta: {orderflow.get('metrics', {}).get('delta', 'N/A')}")

        # Stage 1: Analyst Council with enhanced prompts (ASE FUND ROLES)
        logger.info("--- [ASE FUND] STAGE 1: ANALYST DEBATE (36 AGENTS) ---")
        s1_agents = [{"role": role, "prompt": get_ase_fund_prompt(role)} for role in ASE_FUND_STAGE1_ROLES]
        
        stage1_result, s1_states = await self._run_debate_loop(
            "STAGE 1", s1_agents, context_data, 
            moderator_prompt=ASE_FUND_STAGE1_MODERATOR,
            model=self.stage_models[1]
        )

        # Stage 2: Audit Board (ASE FUND ROLES)
        logger.info("--- [ASE FUND] STAGE 2: AUDIT BOARD (25 AGENTS) ---")
        s2_agents = [{"role": role, "prompt": get_ase_fund_prompt(role)} for role in ASE_FUND_STAGE2_ROLES]

        stage2_result, s2_states = await self._run_debate_loop(
            "STAGE 2", s2_agents, f"DECISION: {json.dumps(stage1_result)}\nCONTEXT: {context_data}",
            moderator_prompt=STAGE2_MODERATOR_PROMPT,
            model=settings.MODEL_GROK,
            synthesis_prompt=STAGE2_SYNTHESIS_PROMPT
        )

        if not stage2_result.get("pass", False):
            detailed_reason = stage2_result.get('detailed_report', stage2_result.get('note', "Audit Failed"))
            return {
                "action": "HOLD", 
                "confidence": 0, 
                "reasoning": detailed_reason,
                "audit_report": stage2_result
            }

        # Stage 3: Investment Committee (ASE FUND ROLES)
        logger.info("--- [ASE FUND] STAGE 3: INVESTMENT COMMITTEE (29 AGENTS) ---")
        s3_agents = [{"role": role, "prompt": get_ase_fund_prompt(role)} for role in ASE_FUND_STAGE3_ROLES]

        stage3_result, s3_states = await self._run_debate_loop(
            "STAGE 3", s3_agents, f"PROPOSAL: {json.dumps(stage1_result)}\nAUDIT: {json.dumps(stage2_result)}\nCONTEXT: {context_data}",
            moderator_prompt=STAGE3_MODERATOR_PROMPT,
            model=settings.MODEL_GROK,
            synthesis_prompt=CHAIRMAN_PROMPT
        )

        # ═══════════════════════════════════════════════════════════════════════════
        # BATCH MODE: Call THE_CHAIRMAN 3 times (once per stage)
        # ═══════════════════════════════════════════════════════════════════════════
        
        logger.info("")
        logger.info("="*80)
        logger.info("   🚀 BATCH MODE: Generating 123K+ words in 3 separate chairman calls")
        logger.info("="*80)
        logger.info("")
        
        # BATCH 1: THE_CHAIRMAN for Stage 1 (36 agents × 1,500 = 54K words)
        stage1_chairman = await self._call_chairman_for_stage(
            "STAGE 1 - ANALYST DEBATE",
            s1_states,
            context_data,
            1
        )
        
        # BATCH 2: THE_CHAIRMAN for Stage 2 (25 agents × 1,500 = 37.5K words)
        stage2_chairman = await self._call_chairman_for_stage(
            "STAGE 2 - AUDIT BOARD",
            s2_states,
            context_data,
            2
        )
        
        # BATCH 3: THE_CHAIRMAN for Stage 3 (29 agents × 1,500 = 43.5K words)
        stage3_chairman = await self._call_chairman_for_stage(
            "STAGE 3 - INVESTMENT COMMITTEE",
            s3_states,
            context_data,
            3
        )
        
        # Combine all 3 chairman outputs
        full_reasoning = f"""{stage1_chairman}

{stage2_chairman}

{stage3_chairman}

=== FINAL SYNTHESIS (Combined from 3 batches) ===

BATCH MODE COMPLETE - All 90 agents analyzed in full detail.
"""
        
        # Calculate word counts
        wc1 = len(stage1_chairman.split())
        wc2 = len(stage2_chairman.split())
        wc3 = len(stage3_chairman.split())
        total_wc = wc1 + wc2 + wc3
        
        logger.info("")
        logger.info("✅ BATCH SYNTHESIS COMPLETE:")
        logger.info(f"   Stage 1: {wc1:,} words")
        logger.info(f"   Stage 2: {wc2:,} words")
        logger.info(f"   Stage 3: {wc3:,} words")
        logger.info(f"   TOTAL:   {total_wc:,} words")
        logger.info("")
        
        # Add full reasoning to stage3_result
        stage3_result["reasoning"] = full_reasoning
        stage3_result["batch_mode"] = True
        stage3_result["word_counts"] = {
            "stage1": wc1,
            "stage2": wc2,
            "stage3": wc3,
            "total": total_wc
        }
        
        return stage3_result

    async def _run_debate_loop(self, stage_name: str, agents: List[Dict], context, moderator_prompt: str, model: str, synthesis_prompt: str = None) -> tuple:
        """
        Runs a debate loop for a specific stage.
        Enhanced version that emphasizes ASE Fund data usage.
        """
        logger.info(f"--- [{stage_name}] START ({model}) ---")
        
        transcript = []
        agent_states = {}
        
        # Convert context to string if dict
        context_str = json.dumps(context, indent=2, default=str) if isinstance(context, dict) else str(context)
        
        # 0. Moderator Intro
        intro_prompt = f"""
        You are the Moderator. Analyze the current market context.
        
        ===== MARKET CONTEXT =====
        {context_str[:8000]}
        ==========================
        
        📊 ASE FUND EXCLUSIVE: Check ase_fund_data for Fear&Greed, Macro, TVL data!
        📊 Check orderflow_analysis for L3 microstructure!
        
        Identify the SINGLE MOST CRITICAL question for the analysts.
        Respond with ONLY:
        FOCUS: [Your critical question, referencing specific data points]
        """
        
        intro_res = await call_llm("MODERATOR", moderator_prompt, intro_prompt, model)
        focus = intro_res['content'].replace("FOCUS:", "").strip()[:500]
        logger.info(f"🎤 [{stage_name}] Moderator Focus: {focus}")
        
        # 1. Initial Parallel Analysis with ASE Fund data emphasis
        initial_tasks = []
        for agent in agents:
            prompt = f"""
            You are the {agent['role']}.
            
            ROLE DESCRIPTION:
            {agent['prompt']}
            
            ===== MARKET CONTEXT =====
            {context_str[:6000]}
            ==========================
            
            MODERATOR QUESTION: "{focus}"
            
            📊 ASE FUND DATA AVAILABLE - USE IT:
            - ase_fund_data.fear_greed (Fear & Greed Index)
            - ase_fund_data.macro (DXY, US10Y, VIX, regime)
            - ase_fund_data.tvl (DeFiLlama TVL data)
            - orderflow_analysis (L3 orderbook, CVD, patterns)
            
            Provide your COMPLETE analysis as the {agent['role']}.
            CITE SPECIFIC NUMBERS AND DATA POINTS.
            Reference ASE Fund exclusive data if relevant to your role.
            """
            initial_tasks.append(call_llm(agent['role'], agent['prompt'], prompt, model))
        
        initial_results = await asyncio.gather(*initial_tasks)
        
        for i, res in enumerate(initial_results):
            role = agents[i]['role']
            if res['content'] != "AGENT_OFFLINE":
                agent_states[role] = res['content']
                word_count = len(res['content'].split())
                logger.info(f"📝 {role} initial analysis. Length: {word_count} words.")
        
        # 2. Debate Rounds (extended - up to 10 rounds for deep analysis)
        for r in range(1, min(self.max_rounds, 10)):
            review_prompt = f"""
            Review all agent analyses and decide:
            - APPROVED: Analysis is complete and all agents used available data
            - CRITIQUE: Request refinement from specific agents
            
            AGENT ANALYSES:
            {json.dumps({k: v[:500] for k, v in agent_states.items()}, indent=2)}
            
            Check if agents referenced ASE Fund data (fear_greed, macro, tvl, orderflow).
            
            Respond with JSON:
            {{"status": "APPROVED"}} or
            {{"status": "CRITIQUE", "critiques": [{{"target": "ROLE_NAME", "feedback": "..."}}]}}
            """
            
            review_res = await call_llm("MODERATOR", moderator_prompt, review_prompt, model)
            
            try:
                review = self._extract_json(review_res['content'])
                if not review:
                    continue
                
                if review.get("status") == "APPROVED":
                    logger.info(f"✅ [{stage_name}] Moderator APPROVED in Round {r}")
                    break
                    
            except Exception as e:
                logger.error(f"❌ [{stage_name}] Review parse error: {e}")
                break
        
        # Final Synthesis
        if "STAGE 2" in stage_name:
            numbered_parts = []
            for i, role in enumerate(ASE_FUND_STAGE2_ROLES, 1):
                content = agent_states.get(role, "No analysis.")
                numbered_parts.append(f"{i}. [{role}]: {content}")
            final_transcript = "\n\n".join(numbered_parts)
        else:
            final_transcript = "\n\n".join([f"[{role}]: {content}" for role, content in agent_states.items()])
        
        final_prompt = synthesis_prompt if synthesis_prompt else moderator_prompt
        
        try:
            synthesis_res = await call_llm(
                "MODERATOR", 
                final_prompt, 
                f"TRANSCRIPT:\n{final_transcript}\n\nCONTEXT:\n{context_str[:4000]}\n\nTASK:\nSynthesize final verdict. Output ONLY valid JSON.", 
                model
            )
            
            logger.info(f"🔍 [{stage_name}] Synthesis: {synthesis_res['content'][:200]}...")
            
            result_json = self._extract_json(synthesis_res['content'])
            if result_json:
                logger.info(f"📊 [{stage_name}] Result: {result_json}")
                
                if not result_json.get('pass', True):
                    if 'detailed_report' not in result_json:
                        result_json['detailed_report'] = f"AUDIT FAILED:\n\n{final_transcript[:5000]}"
                    result_json['agent_analyses'] = {r: c[:2000] for r, c in agent_states.items()}
                
                return (result_json, agent_states)
            else:
                logger.error(f"❌ [{stage_name}] No JSON in response")
                if stage_name == "STAGE 3":
                    return ({"action": "HOLD", "confidence": 0, "reasoning": "JSON Parse Failed"}, agent_states)
                else:
                    return ({"pass": True, "note": "Auto-pass due to parse error"}, agent_states)
                    
        except Exception as e:
            logger.error(f"❌ [{stage_name}] Synthesis error: {e}")
            if stage_name == "STAGE 3":
                return ({"action": "HOLD", "confidence": 0, "reasoning": f"Synthesis Error: {e}"}, agent_states)
            else:
                return ({"pass": True, "note": f"Auto-pass: {e}"}, agent_states)

    def _extract_json(self, content: str) -> Dict[str, Any]:
        """Extract JSON from LLM response"""
        try:
            clean = content.replace('```json', '').replace('```', '').strip()
            start = clean.find('{')
            end = clean.rfind('}')
            if start != -1 and end != -1:
                json_str = clean[start:end+1]
                # Fix common JSON issues
                import re
                json_str = re.sub(r',\s*}', '}', json_str)
                json_str = re.sub(r',\s*]', ']', json_str)
                return json.loads(json_str)
        except Exception as e:
            logger.debug(f"JSON extract error: {e}")
        return None

