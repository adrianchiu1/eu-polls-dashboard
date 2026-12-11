// One party's weekly support: a random walk seen through polls with house effects.
// noncentred = 1 writes the walk as scaled steps, which samples properly when the walk barely moves
// (small parties polled at 0 to 2 per cent); the centred form suits tracks with plenty of data.
data {
  int<lower=2> T;
  int<lower=1> N;
  int<lower=1> H;
  array[N] int<lower=1, upper=T> week;
  array[N] int<lower=1, upper=H> house;
  vector[N] y;
  vector<lower=0>[N] se;
  int<lower=0, upper=1> noncentred;
}
parameters {
  real theta1;
  vector[T - 1] step;
  real<lower=0> sigma;
  vector[H] house_raw;
  real<lower=0> tau_house;
  real<lower=0> tau_extra;
}
transformed parameters {
  vector[T] theta;
  vector[H] delta = tau_house * (house_raw - mean(house_raw));
  theta[1] = theta1;
  if (noncentred) theta[2:T] = theta1 + sigma * cumulative_sum(step);
  else theta[2:T] = step;
}
model {
  theta1 ~ normal(y[1], 10);
  if (noncentred) step ~ std_normal();
  else step ~ normal(theta[1:(T - 1)], sigma);
  sigma ~ normal(0, 0.5);
  house_raw ~ std_normal();
  tau_house ~ normal(0, 1.5);
  tau_extra ~ normal(0, 1.5);
  y ~ normal(theta[week] + delta[house], sqrt(square(se) + square(tau_extra)));
}
