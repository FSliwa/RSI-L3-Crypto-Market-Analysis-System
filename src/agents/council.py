
import json
import logging
import asyncio
from typing import List, Dict, Any
from src.config.legacy_config import get_settings
from agents.prompts import (
    AGENT_POOL, 
    get_prompt,
    STAGE1_MODERATOR_PROMPT,
    STAGE2_MODERATOR_PROMPT,
    CHAIRMAN_PROMPT
)
from utils.llm_client import call_llm

logger = logging.getLogger("DeepCouncil")
settings = get_settings()

# ═══════════════════════════════════════════════════════════════════════════════
# AGENT VOTE WEIGHTS - L3 Orderflow agents have 2x weight (most predictive for scalping)
# ═══════════════════════════════════════════════════════════════════════════════
AGENT_VOTE_WEIGHTS = {
    # L3 Orderflow agents - 2x weight (double importance)
    "ORDERFLOW_MICROSTRUCTURE_ANALYST": 2.0,
    "L3_ADVANCED_ORDERFLOW_ANALYST": 2.0,
    "POC_VOLUME_PROFILE_STRATEGIST": 1.8,
    
    # Liquidation & Market Structure - enhanced weights
    "LIQUIDATION_HUNTER": 1.8,
    "DERIVATIVES_TRADER": 1.5,
    
    # Technical analysis weighted
    "TECHNICAL_CHARTIST": 1.3,
    "VOLATILITY_TRADER": 1.3,
    
    # Standard weight for all other agents
    "default": 1.0
}

def get_agent_weight(role: str) -> float:
    """Get the voting weight for an agent. L3 orderflow agents have 2x weight."""
    return AGENT_VOTE_WEIGHTS.get(role, AGENT_VOTE_WEIGHTS["default"])

class DeepCouncil:
    def __init__(self):
        self.max_rounds = settings.MAX_ROUNDS
        # Initialize models for each stage
        self.stage_models = {
            1: settings.MODEL_GROK,   # Stage 1: Grok 4.1 Fast Reasoning
            2: settings.MODEL_GROK,   # Stage 2: Grok 4.1 Fast Reasoning
            3: settings.MODEL_GROK    # Stage 3: Grok 4.1 Fast Reasoning
        }

    async def run_pipeline(self, symbol: str, context_data: Dict[str, Any]):
        """
        Orchestrates the full 3-Stage Council Process with 10-Round Debates.
        """
        logger.info(f"⚖️ Convening Deep Council for {symbol}...")

        # Format context for LLMs (This line is kept but its usage changes in the new pipeline)
        context_str = self._format_context(context_data)

        # Stage 1: Analyst Council (Idea Generation)
        logger.info("--- STAGE 1: ANALYST DEBATE (24 AGENTS) ---")
        from agents.prompts import STAGE1_ROLES, STAGE2_ROLES, STAGE3_ROLES, STAGE2_SYNTHESIS_PROMPT, STAGE1_MODERATOR_PROMPT, STAGE2_MODERATOR_PROMPT, STAGE3_MODERATOR_PROMPT
        
        s1_agents = [{"role": role, "prompt": get_prompt(role)} for role in STAGE1_ROLES]
        
        stage1_result = await self._run_debate_loop(
            "STAGE 1", s1_agents, context_data, 
            moderator_prompt=STAGE1_MODERATOR_PROMPT, # Dedicated Stage 1 Moderator
            model=self.stage_models[1] # Use configured model (Grok)
        )

        # Stage 2: Audit Board (Verification)
        logger.info("--- STAGE 2: AUDIT BOARD (24 AGENTS) ---")
        s2_agents = [{"role": role, "prompt": get_prompt(role)} for role in STAGE2_ROLES]

        stage2_result = await self._run_debate_loop(
            "STAGE 2", s2_agents, f"DECISION: {json.dumps(stage1_result)}\nCONTEXT: {context_data}",
            moderator_prompt=STAGE2_MODERATOR_PROMPT, # Dedicated Stage 2 Moderator
            model=settings.MODEL_GROK, # Grok 4.1
            synthesis_prompt=STAGE2_SYNTHESIS_PROMPT # Use specific prompt for Audit Board synthesis
        )

        if not stage2_result.get("pass", False):
            # Return full detailed report on failure
            # Use detailed_report if available, otherwise fall back to note
            detailed_reason = stage2_result.get('detailed_report', stage2_result.get('note', "Audit Failed (No details provided)."))
            return {
                "action": "HOLD", 
                "confidence": 0, 
                "reasoning": detailed_reason,
                "audit_report": stage2_result
            }

        # Stage 3: Investment Committee (Final Decision)
        logger.info("--- STAGE 3: INVESTMENT COMMITTEE (24 AGENTS) ---")
        s3_agents = [{"role": role, "prompt": get_prompt(role)} for role in STAGE3_ROLES]

        stage3_result = await self._run_debate_loop(
            "STAGE 3", s3_agents, f"PROPOSAL: {json.dumps(stage1_result)}\nAUDIT: {json.dumps(stage2_result)}\nCONTEXT: {context_data}",
            moderator_prompt=STAGE3_MODERATOR_PROMPT, # Dedicated Stage 3 Moderator
            model=settings.MODEL_GROK, # Grok 4.1
            synthesis_prompt=CHAIRMAN_PROMPT # Chairman makes the final decision (use proper prompt)
        )

        # Final decision from Stage 3
        return stage3_result

    async def _run_debate_loop(self, stage_name: str, agents: List[Dict], context: str, moderator_prompt: str, model: str = settings.MODEL_CLAUDE, synthesis_prompt: str = None):
        """
        Runs a debate loop for a specific stage.
        """
        logger.info(f"--- {stage_name} START ({model}) ---")
        
        transcript = []
        agent_states = {}
        
        # 0. Moderator Intro (Set the Stage)
        intro_system_prompt = "You are the Moderator of a high-stakes crypto debate. Your goal is to set the stage and ask the most critical question."
        
        intro_prompt = f"""
        You are the Moderator. Analyze the current market context.
        
        CONTEXT:
        {context}
        
        TASK:
        Set the specific focus for this debate stage ({stage_name}). 
        What is the most critical question the agents must answer?
        Keep it to 1-2 sentences.
        Output ONLY the question/focus as plain text.
        """
        
        mod_intro_res = await call_llm("MODERATOR", intro_system_prompt, intro_prompt, model)
        debate_focus = mod_intro_res['content']
        logger.info(f"🎤 [{stage_name}] Moderator Focus: {debate_focus}")
        
        # 1. Initial Round (Round 0)
        tasks = []
        for agent in agents:
            user_prompt = f"""
            Context: {context}
            
            MODERATOR INSTRUCTION:
            "{debate_focus}"
            
            Your role: {agent['role']}. Provide your initial analysis focusing on the Moderator's instruction.
            """
            tasks.append(call_llm(agent['role'], agent['prompt'], user_prompt, model))
        
        results = await asyncio.gather(*tasks)
        
        # Store initial results
        for res in results:
            if res['content'] != "AGENT_OFFLINE":
                agent_states[res['role']] = res['content']
                word_count = len(res['content'].split())
                logger.info(f"📝 {res['role']} initial analysis. Length: {word_count} words.")

        # 2. Active Discussion Loop
        for r in range(1, self.max_rounds + 1):
            # Reconstruct transcript
            current_transcript = "\n\n".join([f"[{role}]: {content}" for role, content in agent_states.items()])
            
            # Moderator Review
            # Get list of agent roles for this stage
            agent_role_names = [a['role'] for a in agents]
            roles_str = ", ".join(agent_role_names)
            
            review_prompt = f"""
            You are the Moderator. Review the debate.
            
            TRANSCRIPT:
            {current_transcript}

            CONTEXT:
            {context}
            
            AVAILABLE AGENT ROLES FOR CRITIQUE (use EXACT names):
            {roles_str}

            TASK:
            Check for errors, contradictions, hallucinations, or missing data.
            - If the analysis is solid and complete, output JSON: {{ "status": "APPROVED" }}
            - If an agent made a mistake, output JSON with "critiques" list. Use EXACT role names from the list above.
            
            Example: {{"status": "CRITIQUE", "critiques": [{{"target": "QUANT_AUDITOR", "feedback": "..."}}]}}
            
            CRITICAL: Use EXACT role names from the AVAILABLE AGENT ROLES list. Do NOT invent names like "STAGE1_AGENT".
            """
            
            mod_res = await call_llm("MODERATOR", moderator_prompt, review_prompt, model)
            mod_content = mod_res['content']
            
            if mod_content == "AGENT_OFFLINE":
                logger.warning(f"⚠️ [{stage_name}] Moderator offline, skipping round {r}.")
                break

            try:
                review = self._extract_json(mod_content)
                if not review:
                    logger.warning(f"⚠️ [{stage_name}] No JSON found in review: {mod_content[:50]}...")
                    continue
                
                if review.get("status") == "APPROVED":
                    logger.info(f"✅ [{stage_name}] Moderator APPROVED analysis in Round {r}.")
                    break
                
                elif review.get("status") == "CRITIQUE":
                    critiques = review.get("critiques", [])
                    if not critiques:
                        # Fallback for old format or single critique
                        target = review.get("target")
                        feedback = review.get("feedback")
                        if target and feedback:
                            critiques = [{"target": target, "feedback": feedback}]
                    
                    if not critiques:
                        logger.warning(f"⚠️ [{stage_name}] Moderator output CRITIQUE but no targets found.")
                        continue

                    logger.info(f"🔄 [{stage_name}] Round {r}: Critiquing {len(critiques)} agents: {[c['target'] for c in critiques]}")
                    
                    refine_tasks = []
                    target_roles = []

                    for critique in critiques:
                        target = critique.get("target")
                        feedback = critique.get("feedback")
                        
                        # Find target agent
                        target_agent = next((a for a in agents if a['role'] == target), None)
                        if target_agent:
                            refine_prompt = f"""
                            You are the {target}.
                            
                            YOUR PREVIOUS ANALYSIS:
                            {agent_states.get(target, '')}

                            MODERATOR FEEDBACK:
                            "{feedback}"

                            TASK:
                            Update and improve your analysis based on the feedback. 
                            PROVIDE EXTENSIVE DETAIL. Cite specific numbers, dates, and data points. 
                            Do not summarize; expand on your reasoning.
                            CRITICAL: Your response must be at least 1000 words long. Deep dive into every aspect.
                            """
                            refine_tasks.append(call_llm(target, target_agent['prompt'], refine_prompt, model))
                            target_roles.append(target)
                        else:
                            logger.warning(f"⚠️ [{stage_name}] Moderator targeted unknown role: {target}")

                    if refine_tasks:
                        refine_results = await asyncio.gather(*refine_tasks)
                        for i, res in enumerate(refine_results):
                            role = target_roles[i]
                            if res['content'] != "AGENT_OFFLINE":
                                agent_states[role] = res['content']
                                word_count = len(res['content'].split())
                                logger.info(f"📝 {role} updated analysis. Length: {word_count} words.")
                        
            except Exception as e:
                logger.error(f"❌ [{stage_name}] Error parsing review: {e}")
                break

        # Final Transcript Construction - NUMBERED for Stage 2 agents
        # INCLUDE VOTING WEIGHTS for L3 agents
        if "STAGE 2" in stage_name:
            # Build numbered transcript for Stage 2 (audit agents)
            # NOTE: Do NOT truncate! Full analysis is critical for accurate synthesis.
            from agents.prompts import STAGE2_ROLES
            numbered_parts = []
            for i, role in enumerate(STAGE2_ROLES, 1):
                content = agent_states.get(role, "No analysis provided.")
                weight = get_agent_weight(role)
                weight_note = f" ⚡[WEIGHT: {weight}x]" if weight > 1.0 else ""
                # FULL CONTENT - no truncation to preserve all calculations
                numbered_parts.append(f"{i}. [{role}]{weight_note}: {content}")
            final_transcript = "\n\n".join(numbered_parts)
        else:
            # For other stages, include weight info
            parts = []
            for role, content in agent_states.items():
                weight = get_agent_weight(role)
                weight_note = f" ⚡[WEIGHT: {weight}x - L3 ORDERFLOW]" if weight > 1.0 else ""
                parts.append(f"[{role}]{weight_note}: {content}")
            final_transcript = "\n\n".join(parts)
        
        # Final Synthesis
        # Use specific synthesis prompt if provided, otherwise default to moderator prompt
        final_prompt = synthesis_prompt if synthesis_prompt else moderator_prompt
        
        try:
            synthesis_res = await call_llm(
                "MODERATOR", 
                final_prompt, 
                f"TRANSCRIPT:\n{final_transcript}\n\nCONTEXT:\n{context}\n\nTASK:\nSynthesize the final verdict. Output ONLY valid JSON.", 
                model
            )
            
            logger.info(f"🔍 [{stage_name}] Synthesis LLM returned: {synthesis_res['content'][:200]}...")
            
            # Extract JSON from synthesis
            result_json = self._extract_json(synthesis_res['content'])
            if result_json:
                # Log synthesis result for debugging
                logger.info(f"📊 [{stage_name}] Synthesis Result: {result_json}")
                
                # If audit failed, ALWAYS include full agent transcript for forensics
                if not result_json.get('pass', True):
                    # Log the detailed report
                    if 'detailed_report' in result_json:
                        logger.warning(f"🔴 [{stage_name}] AUDIT FAILED - Detailed Report:")
                        logger.warning(f"   {result_json['detailed_report']}")
                    else:
                        # Fallback: use the numbered transcript as detailed_report
                        logger.warning(f"🔴 [{stage_name}] AUDIT FAILED - Using full transcript as report")
                        result_json['detailed_report'] = f"AUDIT FAILED. FULL AGENT ANALYSIS:\n\n{final_transcript}"
                    
                    # Also attach raw agent states for maximum detail
                    result_json['agent_analyses'] = {role: content[:2000] for role, content in agent_states.items()}
                
                return result_json
            else:
                logger.error(f"❌ [{stage_name}] No JSON found in content: {synthesis_res['content'][:200]}...")
                # Return appropriate fallback based on stage
                if stage_name == "STAGE 3":
                    return {
                        "action": "HOLD", 
                        "confidence": 0, 
                        "reasoning": "Chairman failed to output valid JSON. Manual review recommended.",
                        "note": "JSON parsing failed"
                    }
                else:
                    return {"pass": False, "note": "Moderator failed to output JSON."}
        except Exception as e:
            logger.error(f"❌ [{stage_name}] Synthesis Exception: {e}")
            # Return appropriate fallback based on stage
            if stage_name == "STAGE 3":
                return {
                    "action": "HOLD",
                    "confidence": 0,
                    "reasoning": f"Synthesis error: {str(e)}",
                    "note": f"Exception: {str(e)}"
                }
            else:
                return {"pass": False, "note": f"Synthesis error: {str(e)}"}

    def _extract_json(self, content: str) -> Dict[str, Any]:
        """
        Robustly extracts JSON from LLM output, handling markdown blocks, 
        multiline strings, and common JSON errors.
        
        FIXED: Now handles multiline strings in JSON values (e.g., long "note" fields)
        """
        if not content:
            return None
            
        try:
            # 1. Clean markdown code blocks
            clean_content = content.replace('```json', '').replace('```', '').strip()
            
            # 2. Find JSON boundaries
            import re
            start_idx = clean_content.find('{')
            end_idx = clean_content.rfind('}')
            
            if start_idx == -1 or end_idx == -1 or start_idx >= end_idx:
                logger.debug("No valid JSON braces found")
                return None
                
            json_str = clean_content[start_idx:end_idx+1]
            
            # 3. Try direct parse first (fastest path)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
            
            # 4. Fix common LLM JSON errors
            # Fix trailing commas
            json_str = re.sub(r',\s*}', '}', json_str)
            json_str = re.sub(r',\s*]', ']', json_str)
            
            # 5. Try again after basic fixes
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
            
            # 6. Handle multiline strings by escaping newlines inside quotes
            # This is the key fix for Stage 2 synthesis
            try:
                # Replace actual newlines inside JSON string values with escaped \\n
                # We do this by finding strings and escaping their contents
                fixed_str = self._escape_multiline_strings(json_str)
                return json.loads(fixed_str)
            except json.JSONDecodeError:
                pass
            
            # 7. Manual field extraction as last resort
            result = self._extract_fields_manually(json_str)
            if result:
                return result
                
            # 8. AST literal_eval fallback for Python-style dicts
            try:
                import ast
                return ast.literal_eval(json_str)
            except:
                pass
                
            logger.debug(f"All JSON parse attempts failed for: {json_str[:100]}...")
            return None
            
        except Exception as e:
            logger.debug(f"_extract_json exception: {e}")
            return None
    
    def _escape_multiline_strings(self, json_str: str) -> str:
        """
        Escapes newlines inside JSON string values.
        This handles cases where LLM outputs multiline content in JSON string fields.
        """
        result = []
        in_string = False
        escape_next = False
        
        for i, char in enumerate(json_str):
            if escape_next:
                result.append(char)
                escape_next = False
                continue
                
            if char == '\\':
                escape_next = True
                result.append(char)
                continue
                
            if char == '"' and not escape_next:
                in_string = not in_string
                result.append(char)
                continue
                
            if char == '\n' and in_string:
                # Escape the newline inside a string
                result.append('\\n')
            elif char == '\r' and in_string:
                # Escape carriage return
                result.append('\\r')
            elif char == '\t' and in_string:
                # Escape tab
                result.append('\\t')
            else:
                result.append(char)
                
        return ''.join(result)
    
    def _extract_fields_manually(self, json_str: str) -> Dict[str, Any]:
        """
        Manually extracts known fields from malformed JSON.
        This is a fallback when json.loads fails.
        """
        result = {}
        
        try:
            import re
            
            # Extract "pass" field (boolean)
            pass_match = re.search(r'"pass"\s*:\s*(true|false)', json_str, re.IGNORECASE)
            if pass_match:
                result['pass'] = pass_match.group(1).lower() == 'true'
            
            # Extract "status" field (string)
            status_match = re.search(r'"status"\s*:\s*"([^"]*)"', json_str)
            if status_match:
                result['status'] = status_match.group(1)
            
            # Extract "note" field (string - first line only for safety)
            note_match = re.search(r'"note"\s*:\s*"([^"]*)', json_str)
            if note_match:
                # Take only first 200 chars to avoid issues
                note = note_match.group(1)[:200]
                # Clean any remaining newlines
                note = note.replace('\n', ' ').replace('\r', '').strip()
                result['note'] = note
            
            # Extract "action" field (string)
            action_match = re.search(r'"action"\s*:\s*"([^"]*)"', json_str)
            if action_match:
                result['action'] = action_match.group(1)
            
            # Extract "confidence" field (number)
            conf_match = re.search(r'"confidence"\s*:\s*(\d+)', json_str)
            if conf_match:
                result['confidence'] = int(conf_match.group(1))
            
            # Extract "reasoning" field (string - first line only)
            reason_match = re.search(r'"reasoning"\s*:\s*"([^"]*)', json_str)
            if reason_match:
                reasoning = reason_match.group(1)[:500]
                reasoning = reasoning.replace('\n', ' ').replace('\r', '').strip()
                result['reasoning'] = reasoning
            
            # Extract "detailed_report" field (for Stage 2 rejections)
            detailed_match = re.search(r'"detailed_report"\s*:\s*"([^"]*)', json_str)
            if detailed_match:
                detailed = detailed_match.group(1)[:2000]  # Longer limit for detailed reports
                detailed = detailed.replace('\n', ' ').replace('\r', '').strip()
                result['detailed_report'] = detailed
                
            # Only return if we found at least one key field
            if 'pass' in result or 'status' in result or 'action' in result:
                logger.info(f"📋 Manually extracted JSON fields: {list(result.keys())}")
                return result
                
        except Exception as e:
            logger.debug(f"Manual field extraction failed: {e}")
            
        return None

    async def _get_chairman_decision(self, proposal: str, audit: str, context: str):
        '''
        Final call to the Chairman model.
        '''
        user_prompt = (
            f"MARKET DATA:\n{context}\n\n"
            f"ANALYST DEBATE:\n{proposal}\n\n"
            f"AUDIT REPORT:\n{audit}\n\n"
            f"TASK:\nIssue the Final Verdict. Output valid JSON."
        )
        
        response = await call_llm("CHAIRMAN", CHAIRMAN_PROMPT, user_prompt, "claude")
        
        try:
            # Extract JSON from response
            content = response['content']
            json_start = content.find('{')
            json_end = content.rfind('}') + 1
            if json_start != -1 and json_end != -1:
                decision = json.loads(content[json_start:json_end])
                return decision
            else:
                logger.error("❌ Chairman output invalid JSON")
                return {"action": "HOLD", "confidence": 0, "reasoning": "JSON Parsing Failed"}
        except Exception as e:
            logger.error(f"❌ Chairman Error: {e}")
            return {"action": "HOLD", "confidence": 0, "reasoning": "Chairman Exception"}

    def _format_context(self, data: Dict[str, Any]) -> str:
        '''
        Converts the raw data dictionary into a readable string for the LLM.
        '''
        return json.dumps(data, indent=2, default=str)
