pub use nlh::settlement::RakeConditionContext;

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
pub struct CompiledRakeCondition {
    bits: [u64; 5],
}

impl CompiledRakeCondition {
    fn from_predicate(matches: impl Fn(RakeConditionContext) -> bool) -> Self {
        let mut bits = [0; 5];
        for flop_dealt in [false, true] {
            for showdown in [false, true] {
                for players_dealt in 2..=9 {
                    for players_saw_flop in 0..=9 {
                        let context = RakeConditionContext {
                            flop_dealt,
                            showdown,
                            players_dealt,
                            players_saw_flop,
                        };
                        if matches(context) {
                            let index = context_index(context);
                            bits[index / 64] |= 1_u64 << (index % 64);
                        }
                    }
                }
            }
        }
        Self { bits }
    }

    pub fn matches(self, context: RakeConditionContext) -> bool {
        let index = context_index(context);
        self.bits[index / 64] & (1_u64 << (index % 64)) != 0
    }

    /// True when the condition matches no context in the compiled truth
    /// table at all (e.g. `players_dealt > 20`), so it can never fire.
    pub fn is_never(self) -> bool {
        self.bits.iter().all(|word| *word == 0)
    }
}

/// Parse once. A predicate is a mask over all 320 contexts, so boolean
/// operators can combine their operands directly, without an expression arena.
pub fn compile(source: &str) -> Result<CompiledRakeCondition, String> {
    let mut parser = Parser {
        source: source.as_bytes(),
        position: 0,
    };
    let value = parser.parse_or()?;
    parser.skip_space();
    if parser.position != parser.source.len() {
        return Err(format!(
            "unexpected token at byte {} in rake condition",
            parser.position
        ));
    }
    Ok(value)
}

fn context_index(context: RakeConditionContext) -> usize {
    ((((context.flop_dealt as usize) * 2 + context.showdown as usize) * 8
        + usize::from(context.players_dealt.saturating_sub(2)))
        * 10)
        + usize::from(context.players_saw_flop)
}

struct Parser<'a> {
    source: &'a [u8],
    position: usize,
}

impl<'a> Parser<'a> {
    fn parse_or(&mut self) -> Result<CompiledRakeCondition, String> {
        let mut value = self.parse_and()?;
        while self.consume("||") {
            for (word, right) in value.bits.iter_mut().zip(self.parse_and()?.bits) {
                *word |= right;
            }
        }
        Ok(value)
    }

    fn parse_and(&mut self) -> Result<CompiledRakeCondition, String> {
        let mut value = self.parse_unary()?;
        while self.consume("&&") {
            for (word, right) in value.bits.iter_mut().zip(self.parse_unary()?.bits) {
                *word &= right;
            }
        }
        Ok(value)
    }

    fn parse_unary(&mut self) -> Result<CompiledRakeCondition, String> {
        let mut negate = false;
        while self.consume("!") {
            negate = !negate;
        }
        let mut value = self.parse_primary()?;
        if negate {
            value.bits = value.bits.map(|word| !word);
        }
        Ok(value)
    }

    fn parse_primary(&mut self) -> Result<CompiledRakeCondition, String> {
        if self.consume("(") {
            let value = self.parse_or()?;
            if !self.consume(")") {
                return Err("missing ')' in rake condition".into());
            }
            return Ok(value);
        }
        match self.identifier()? {
            "true" => Ok(CompiledRakeCondition {
                bits: [u64::MAX; 5],
            }),
            "false" => Ok(CompiledRakeCondition { bits: [0; 5] }),
            "flop_dealt" => Ok(CompiledRakeCondition::from_predicate(|c| c.flop_dealt)),
            "showdown" => Ok(CompiledRakeCondition::from_predicate(|c| c.showdown)),
            "won_without_showdown" => Ok(CompiledRakeCondition::from_predicate(|c| !c.showdown)),
            "players_dealt" => self.numeric_comparison(|c| c.players_dealt),
            "players_saw_flop" => self.numeric_comparison(|c| c.players_saw_flop),
            other => Err(format!("unknown rake condition identifier {other:?}")),
        }
    }

    fn numeric_comparison(
        &mut self,
        count: impl Fn(RakeConditionContext) -> u8,
    ) -> Result<CompiledRakeCondition, String> {
        let operator = ["<=", ">=", "==", "!=", "<", ">"]
            .into_iter()
            .find(|operator| self.consume(operator))
            .ok_or_else(|| "integer rake condition requires a comparison".to_string())?;
        self.skip_space();
        let start = self.position;
        while self
            .source
            .get(self.position)
            .is_some_and(u8::is_ascii_digit)
        {
            self.position += 1;
        }
        if start == self.position {
            return Err("rake condition comparison requires an integer".into());
        }
        let right = std::str::from_utf8(&self.source[start..self.position])
            .map_err(|_| "rake condition is not UTF-8".to_string())?
            .parse::<i64>()
            .map_err(|_| "invalid rake condition integer".to_string())?;
        let compare: fn(i64, i64) -> bool = match operator {
            "<=" => |a, b| a <= b,
            ">=" => |a, b| a >= b,
            "==" => |a, b| a == b,
            "!=" => |a, b| a != b,
            "<" => |a, b| a < b,
            ">" => |a, b| a > b,
            _ => unreachable!(),
        };
        Ok(CompiledRakeCondition::from_predicate(|context| {
            compare(i64::from(count(context)), right)
        }))
    }

    fn identifier(&mut self) -> Result<&'a str, String> {
        self.skip_space();
        let start = self.position;
        while self
            .source
            .get(self.position)
            .is_some_and(|byte| byte.is_ascii_alphanumeric() || *byte == b'_')
        {
            self.position += 1;
        }
        if start == self.position {
            return Err(format!(
                "expected rake condition expression at byte {}",
                self.position
            ));
        }
        std::str::from_utf8(&self.source[start..self.position])
            .map_err(|_| "rake condition is not UTF-8".to_string())
    }

    fn consume(&mut self, token: &str) -> bool {
        self.skip_space();
        let bytes = token.as_bytes();
        if self.source[self.position..].starts_with(bytes) {
            self.position += bytes.len();
            true
        } else {
            false
        }
    }

    fn skip_space(&mut self) {
        while self
            .source
            .get(self.position)
            .is_some_and(u8::is_ascii_whitespace)
        {
            self.position += 1;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn boolean_and_integer_conditions_compile_to_a_truth_table() {
        let condition =
            compile("flop_dealt && players_dealt >= 6 && (showdown || players_saw_flop == 4)")
                .unwrap();
        assert!(condition.matches(RakeConditionContext {
            flop_dealt: true,
            showdown: false,
            players_dealt: 6,
            players_saw_flop: 4,
        }));
        assert!(!condition.matches(RakeConditionContext {
            flop_dealt: true,
            showdown: false,
            players_dealt: 5,
            players_saw_flop: 4,
        }));
        assert!(compile("cards_seen > 3").is_err());
    }

    #[test]
    fn boolean_masks_match_the_predicate_across_word_boundaries() {
        let condition = compile(
            "!(flop_dealt || players_saw_flop != 0) && !!won_without_showdown \
             || showdown && players_dealt >= 5 && players_saw_flop < 7",
        )
        .unwrap();
        for flop_dealt in [false, true] {
            for showdown in [false, true] {
                for players_dealt in 2..=9 {
                    for players_saw_flop in 0..=9 {
                        let context = RakeConditionContext {
                            flop_dealt,
                            showdown,
                            players_dealt,
                            players_saw_flop,
                        };
                        assert_eq!(
                            condition.matches(context),
                            (!flop_dealt && players_saw_flop == 0 && !showdown)
                                || (showdown && players_dealt >= 5 && players_saw_flop < 7),
                            "{context:?}"
                        );
                    }
                }
            }
        }
        assert!(compile("true || unknown").is_err());
        assert!(compile("false && players_dealt <= 9223372036854775808").is_err());
    }

    #[test]
    fn is_never_detects_an_unsatisfiable_condition() {
        assert!(compile("players_dealt > 20").unwrap().is_never());
        assert!(!compile("true").unwrap().is_never());
        assert!(!compile("flop_dealt").unwrap().is_never());
    }
}
