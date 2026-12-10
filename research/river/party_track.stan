// One party's support through time, pooled across pollsters.
// A weekly random walk for true support, a house effect per pollster (centred on zero across
// pollsters), sampling error from each poll's sample size, and extra non-sampling noise.
data {
  int<lower=2> T;                         // weeks
  int<lower=1> N;                         // poll readings
  int<lower=1> H;                         // pollsters
  array[N] int<lower=1, upper=T> week;
  array[N] int<lower=1, upper=H> house;
  vector[N] y;                            // reported share, percentage points
  vector<lower=0>[N] se;                  // sampling standard error, percentage points
}
parameters {
  vector[T] theta;                        // true support each week
  real<lower=0> sigma;                    // weekly drift
  vector[H] house_raw;
  real<lower=0> tau_house;
  real<lower=0> tau_extra;
}
transformed parameters {
  vector[H] delta = tau_house * (house_raw - mean(house_raw));
}
model {
  theta[1] ~ normal(y[1], 10);
  theta[2:T] ~ normal(theta[1:(T - 1)], sigma);
  sigma ~ normal(0, 0.5);
  house_raw ~ std_normal();
  tau_house ~ normal(0, 1.5);
  tau_extra ~ normal(0, 1.5);
  y ~ normal(theta[week] + delta[house], sqrt(square(se) + square(tau_extra)));
}
